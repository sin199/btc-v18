"""After initial results: distinguish changing price anchors from new information."""
from pathlib import Path
import sys
from sklearn.linear_model import LogisticRegression
from model import (np,pd,read,tape,D,CUT,VENUES,SOURCES,prices,settlements,net,
                   targets,review,state)
from score04 import save


def run(src,dest):
    assert __debug__
    dest.mkdir(parents=True)
    change,delay,comparisons,points = [],[],[],[]
    draw = np.random.default_rng(2204).integers(90,size=(10000,13))
    sample = ((draw[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
    for k in VENUES:
        b,m,q,_,_ = tape(k)
        cash = settlements(k,b)
        for track in SOURCES:
            key = dict(venue=k,track=track)
            f = read(src/f'{k}-{track}.csv')
            f = f[f.valid].reset_index(drop=True)
            i,s = f.i.to_numpy(),f.side.to_numpy()
            tr,te = i<CUT-14,i>=CUT
            y = targets(f,b,m)
            x = review(state(b,q,i,s),b,f)
            cols = ['side','first5','buffer','vol','direction','passed','danger','risk']
            raw = x[cols].to_numpy()
            sd = raw[tr].std(0)
            z = np.clip((raw-raw[tr].mean(0))/np.where(sd>1e-10,sd,1.),-5,5)
            assert np.isfinite(z).all() and i[tr].max()+15<CUT
            days = (i[te]-CUT)//D
            def total(w):
                return np.bincount(days,weights=w,minlength=90)[sample].sum(axis=1)
            denom = total(np.ones(te.sum()))
            assert denom.min()>0
            record = f[te][['i','side','risk']].copy().assign(**key)
            for name in ['lost','fresh30','fresh60']:
                target = y[name].to_numpy()
                record[name] = target[te]
                errors = {}
                for width in (4,6,8):
                    lr = LogisticRegression(C=.01,tol=1e-9,max_iter=1000)
                    lr.fit(z[tr,:width],target[tr])
                    assert lr.n_iter_[0]<1000
                    p = lr.predict_proba(z[te,:width])[:,1]
                    record[f'{name}_{width}'] = p
                    errors[width] = (target[te]-p)**2
                for old,new in [(4,6),(6,8),(4,8)]:
                    diff = errors[old]-errors[new]
                    lo,hi = np.quantile(total(diff)/denom,[.003125,.996875])
                    comparisons.append(dict(**key,target=name,n=te.sum(),baseline=old,width=new,
                        base_loss=errors[old].mean(),loss=errors[new].mean(),gain=diff.mean(),
                        lo=lo,hi=hi))
            a,end = prices(m,i,1,30)
            p,last = prices(m,i,6,30)
            original = s*(end-a)>0
            reprice = s*(end-p)>0
            fresh = s*(last-p)>0
            np.testing.assert_array_equal(fresh,y.fresh30)
            record['original'] = original[te].astype(int)
            record['same_end'] = reprice[te].astype(int)
            points.append(record)
            for flag in [True,False]:
                mask = te&(f.risk.to_numpy()==flag)
                label = dict(**key,risk=flag)
                change.append(dict(**label,n=mask.sum(),original=original[mask].sum(),
                    same_end=reprice[mask].sum(),fresh=fresh[mask].sum(),
                    gained=(mask&~original&reprice).sum(),lost=(mask&original&~reprice).sum(),
                    mean_first5=x.first5[mask].mean(),avg_shift=(1e4*s[mask]*(p[mask]/a[mask]-1)).mean()))
                for period in (0,1,2,3):
                    use = mask if not period else mask&((i-CUT)//(30*D)==period-1)
                    j,d = i[use],s[use]
                    for w in (0,1,5):
                        start = (j+2)*5+w
                        t = (start//480+1)*480
                        for h in (30,60):
                            u,v = prices(m,j+1,w,h)
                            crossed = t<=start+h
                            funding = np.zeros(len(j))
                            funding[crossed] = -1e4*d[crossed]*cash[t[crossed]//5]/u[crossed]
                            assert np.isfinite(funding).all()
                            gross = d*(v/u-1)*1e4
                            delay.append(dict(**label,period=period,wait=w,h=h,n=len(j),
                                right=(gross>0).sum(),accuracy=(gross>0).mean(),mean_bp=gross.mean(),
                                net_bp=(net(u,v,d)+funding).mean(),
                                stress_bp=(net(u,v,d,10,5)+funding).mean()))
            print(k,track,te.sum(),flush=True)
    save(pd.concat(points,ignore_index=True),dest/'predictions.csv.gz')
    for name,rows in [('decomposition',change),('delay',delay),('control',comparisons)]:
        save(pd.DataFrame(rows),dest/f'{name}.csv')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
