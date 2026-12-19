"""Independent point-in-time and arithmetic checks. Does not refit the candidates."""
from pathlib import Path
import sys
from scipy.special import expit
from recovery import (np,pd,tape,read,save,observe,PREV,T,F,CUT,D,VENUES,SOURCES,settlements)
from initial05 import state,LEFT,H

eq = np.testing.assert_array_equal


def same(x,y,eps=1e-9):
    np.testing.assert_allclose(x,y,atol=eps,rtol=0,equal_nan=True)


def labels(a,m):
    for r in a.itertuples():
        t = 5*(r.i+1)
        local = m[t:t+62]
        assert r.stamp==T+(r.i+1)*F
        eq([r.entry,r.close30,r.close45,r.close60,r.fresh_entry,r.fresh_close],
           [local[1,0],local[30,3],local[45,3],local[60,3],local[32,0],local[61,3]])
        good = [int((z-r.entry)*r.side>0) for z in local[30:61,3]]
        eq([r.d30,r.d45,r.d60,r.fresh],[good[0],good[15],good[30],int((local[61,3]-local[32,0])*r.side>0)])
        after = good[1:]
        run = any(sum(after[j:j+5])==5 for j in range(26))
        eq([r.ever,r.streak],[any(after),run])
        assert (not r.ever and pd.isna(r.first)) or (r.ever and after.index(1)+31==r.first)
        px = m[t-30:t+31,3]
        unit = max(1.,np.linalg.norm(np.log(px[1:]/px[:-1]))*10000/np.sqrt(2))
        same([r.unit_bp,r.dist],[unit,max(0,r.side*(r.entry-r.close30)*1e4/r.entry)/unit])


def fit_check(tr,a,weight):
    assert ((tr.i.max()+1)*5+66)<CUT*5 and a.i.min()>=CUT
    assert tr.d30.sum()==a.d30.sum()==0
    errors = []
    for name,z in weight.groupby('model'):
        y = z.target.iloc[0]
        x = tr[z.feature].to_numpy(float)
        med = np.nanmedian(x,axis=0)
        same(med,z['median'])
        x = np.where(np.isnan(x),med,x)
        mean = np.mean(x,axis=0)
        scale = np.std(x,axis=0)
        scale[scale<1e-10]=1.
        same(mean,z['mean'])
        same(scale,z.scale)
        w,b = z.coef.to_numpy(),z.intercept.iloc[0]
        norm = lambda x: np.clip((np.where(np.isnan(x),med,x)-mean)/scale,-5,5)
        v = norm(x)
        residual = expit(v@w+b)-tr[y].to_numpy()
        grad = np.r_[residual.sum(),v.T@residual+w/.03]/len(tr)
        errors.append(abs(grad).max())
        same(expit(norm(a[z.feature].to_numpy(float))@w+b),a[name])
    assert len(errors)==4 and max(errors)<1e-5
    for y,p in [('d60','base_end'),('fresh','base_new')]:
        for s in [1,-1]:
            outcome = tr[tr.side==s][y]
            same((1+outcome.sum())/(2+len(outcome)),a.loc[a.side==s,p])
    eq(a.choice,a.side*(a.full_new>=.5))
    return max(errors)


def resample(seed):
    freq = np.zeros((10000,90),int)
    draw = np.random.default_rng(seed).integers(90,size=(10000,13))
    for d in range(90):
        freq[np.arange(len(draw)),(draw[:,d//7]+d%7)%90] += 1
    eq(freq.sum(1),np.full(10000,90))
    return freq


def intervals(freq,i,diff,alpha,row):
    day = (i.to_numpy()-CUT)//D
    n = freq@np.bincount(day,minlength=90)
    delta = freq@np.bincount(day,weights=diff,minlength=90)
    qs = np.quantile(delta/n,[alpha,1-alpha])
    same([row.lo,row.hi],qs)
    same(diff.mean(),row['gain' if 'gain' in row else 'delta'])


def fresh_execution(i,side,m,cash,offset,wait,h):
    start = (i+1)*5+offset+wait
    idx = start//480
    x = m[start,0] if wait else m[start-1,3]
    y = m[start+h-1,3]
    due = (start+h)//480
    charges = -side*np.where(due>idx,cash[due*96],0)
    def after(fee,slip):
        buy = x*(1+side*slip/1e4)
        sell = y*(1-side*slip/1e4)
        return (side*(sell-buy)-fee*(buy+sell)/10000+charges)*10000/x
    return (side*(y-x)>0),after(5,2),after(10,5)


def verify_neighbors(m,q,picks,initial):
    bank = state(m,q,np.arange(LEFT,max(picks.i)+1))
    count = 0
    for kind,z in picks.groupby('kind'):
        j = z[[f'j{x+1}' for x in range(40)]].to_numpy(int)
        i = z.i.to_numpy()
        assert (np.diff(np.sort(j,axis=1),axis=1)>=13).all()
        assert ((i[:,None]-j)*5>61).all() and (i[:,None]-j<=28*D).all()
        start = (j+1)*5+1
        choices = initial.drop_duplicates('i').set_index('i').loc[i]
        for h in H:
            result = m[start+h-1,3]-m[start,0]
            vote = np.sum(result>0,axis=1)-np.sum(result<0,axis=1)
            eq(vote,choices[kind+'_vote'+str(h)])
            eq(np.sign(vote),choices[kind+str(h)])
        # Re-select using scalar prefix inputs and an exclusion mask instead of pairwise checks.
        for row in np.linspace(0,len(z)-1,12,dtype=int):
            t = i[row]
            take = np.arange(t-28*D,t-12)
            stop = 5*(t+1)
            last = state(m[:stop],q[:stop],np.array([t]))[0]
            same(last,bank[t-LEFT])
            n = 7 if kind=='price' else 9
            x = bank[take-LEFT,:n]
            standard = lambda a: np.clip((a-x.mean(0))/np.maximum(x.std(0),1e-10),-5,5)
            distance = np.linalg.norm(standard(x)-standard(last[:n]),axis=1)
            selected = []
            for _ in range(40):
                p = np.argmin(distance)
                selected.append(take[p])
                distance[max(0,p-12):p+13] = np.inf
            eq(j[row],selected)
            count += 1
    return count


def check(src,ctrl,init,dest):
    assert __debug__
    dest.mkdir(parents=True)
    freq,second = resample(2205),resample(2206)
    logs = []
    votes = read(init/'ledger.csv.gz')
    history = read(init/'indices.csv.gz')
    for k in VENUES:
        b,m,q,_,_ = tape(k)
        cash = settlements(k,b)
        count = verify_neighbors(m,q,history[history.venue==k],votes[votes.venue==k])
        print(k,'neighbor checks',count,flush=True)
        for track in SOURCES:
            def pick(path):
                x = read(path)
                return x[(x.venue==k)&(x.track==track)].reset_index(drop=True)
            a = pick(src/'candidates.csv.gz')
            tr = pick(src/'train.csv.gz')
            full = pick(src/'controls.csv.gz')
            labels(tr,m)
            labels(full,m)
            eq(a.i,full[full.d30==0].i)
            eq(a.side,full[full.d30==0].side)
            f = read(PREV/f'inputs/{k}-{track}.csv').set_index('i',drop=False)
            for sub in (tr,a):
                for j in np.linspace(0,len(sub)-1,20,dtype=int):
                    r = sub.iloc[j]
                    end = 5*(r.i+1)+31
                    x = observe(f.loc[[r.i]],m[:end],q[:end])
                    for field in x:
                        if field=='band':
                            assert x[field].iloc[0]==r[field]
                        else:
                            same(x[field].iloc[0],r[field])
            grad = fit_check(tr,a,pick(src/'weights.csv'))
            for _,r in pick(src/'tests.csv').iterrows():
                d = (a[r.ref]-a[r.target])**2-(a[r.candidate]-a[r.target])**2
                intervals(freq,a.i,d,.05/24,r)
            for r in pick(src/'costs.csv').itertuples():
                filters = dict(all=a.i>=CUT,long=a.side==1,short=a.side==-1,keep=a.choice!=0,watch=a.choice==0)
                v = a[filters.get(r.group,a.band==r.group)]
                eq(len(v),r.n)
                if not len(v):
                    continue
                right,pnl,stress = fresh_execution(v.i.to_numpy(),v.side.to_numpy(),m,cash,
                                                31 if r.origin=='fresh' else 0,r.wait,r.hold)
                eq([sum(right),sum(pnl>0)],[r.right,r.positive])
                same([pnl.mean(),stress.mean()],[r.net,r.stress])
            for r in pick(src/'selection.csv').itertuples():
                assert r.n==r.kept+r.removed_right+r.removed_wrong
                assert r.kept==r.right+r.wrong
            z = pick(ctrl/'pairs.csv.gz')
            assert (z.groupby('i').size()==20).all()
            assert not z.control.isin(f.i).any() and not z.duplicated(['i','control']).any()
            assert (z.i-z.control).between(13,28*D).all()
            eq(((z.i+1)%D)//72,((z.control+1)%D)//72)
            eq(z.side,a.set_index('i').loc[z.i,'side'])
            t = (z.control.to_numpy()+1)*5
            s = z.side.to_numpy()
            assert (s*(m[t+30,3]-m[t+1,0])<=0).all()
            eq(z.d60,s*(m[t+60,3]-m[t+1,0])>0)
            eq(z.fresh,s*(m[t+61,3]-m[t+32,0])>0)
            y = pick(init/'ledger.csv.gz')
            eq(y.i,full.i)
            eq(y.side,full.side)
            for r in pick(init/'summary.csv').itertuples():
                if r.group!='all':
                    continue
                side = y.side.to_numpy()
                flow = y[f'flow{r.h}'].to_numpy()
                signs = dict(source=side,flow=flow,price=y[f'price{r.h}'].to_numpy(),
                             agree=np.where(side==flow,side,0))[r.method]
                emitted = signs!=0
                right,pnl,stress = fresh_execution(y.i.to_numpy(),signs,m,cash,0,r.wait,r.h)
                eq([emitted.sum(),right.sum(),sum(~emitted)],[r.sent,r.right,r.watch])
                same([pnl[emitted].mean(),stress[emitted].mean()],[r.net,r.stress])
                if r.method=='flow' and r.h==30 and r.wait==1:
                    delta = right+.5*(~emitted)-y.d30
                    intervals(second,y.i,delta,.00625,pick(init/'tests.csv').iloc[0])
            logs.append(dict(venue=k,track=track,n_train=len(tr),all_test=len(full),n_test=len(a),
                latest_training_end=tr.stamp.max()+66*60000,cut=T+CUT*F,clock_probes=40,
                gradient=grad,references=len(z),vote_checks=2*len(y)*3))
            print(k,track,len(a),'passed',flush=True)
    save(pd.DataFrame(logs),dest/'summary.csv')


if __name__=='__main__':
    check(*map(Path,sys.argv[1:]))
