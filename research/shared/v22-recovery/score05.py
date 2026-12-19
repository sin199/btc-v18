"""All registered comparisons, including failures and price-only controls."""
from collections import defaultdict
from pathlib import Path
import sys
from recovery import (np,pd,T,F,M,N,CUT,D,VENUES,SOURCES,net,read,tape,settlements,
                      TESTS,LEVELS,save,cohorts,fit)


def comparisons(a,out):
    starts = np.random.default_rng(2205).integers(90,size=(10000,13))
    days = ((starts[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
    idx = (a.i.to_numpy()-CUT)//D
    def sumdraw(v):
        return np.bincount(idx,weights=v,minlength=90)[days].sum(axis=1)
    n = sumdraw(np.ones(len(a)))
    assert n.min()>0
    for test,y,ref,candidate in TESTS:
        before = (a[ref]-a[y])**2
        after = (a[candidate]-a[y])**2
        gain = before-after
        lo,hi = np.quantile(sumdraw(gain)/n,[.05/24,1-.05/24])
        out['tests'].append(dict(test=test,target=y,ref=ref,candidate=candidate,n=len(a),
            actual=a[y].mean(),forecast=a[candidate].mean(),old=before.mean(),new=after.mean(),
            gain=gain.mean(),lo=lo,hi=hi,passed=lo>0))
    for measure in ['ever','streak','d45','d60','fresh']:
        lo,hi = np.quantile(sumdraw(a[measure])/n,[.025,.975])
        out['uncertainty'].append(dict(target=measure,n=len(a),count=a[measure].sum(),
            rate=a[measure].mean(),lo=lo,hi=hi))


def summarize(a,out):
    sets = [('all',a),('long',a[a.side==1]),('short',a[a.side==-1]),
            ('separate',a[a.separate==1]),('flat',a[a.signed_bp==0]),
            ('below',a[a.signed_bp<0])]
    for r in ['range','aligned','opposed']:
        sets.append((r,a[a.regime==r]))
    for j in (0,1,2):
        sets.append((f'month{j+1}',a[(a.i-CUT)//(30*D)==j]))
    for level in LEVELS:
        sets.append((level,a[a.band==level]))
    for name,z in sets:
        final = z.d60==1
        earlier = z.d45==1
        keep = z.choice!=0
        right = z.fresh==1
        out['groups'].append(dict(group=name,n=len(z),ever=z.ever.sum(),streak=z.streak.sum(),
            faded=((z.ever==1)&~final).sum(),faded_streak=((z.streak==1)&~final).sum(),
            n45=earlier.sum(),n60=final.sum(),both=(earlier&final).sum(),
            only45=(earlier&~final).sum(),only60=(~earlier&final).sum(),neither=(~earlier&~final).sum(),
            fresh=z.fresh.sum(),recover=z.d60.mean(),new_rate=z.fresh.mean(),
            distance_forecast=z.dist_end.mean(),full_forecast=z.full_end.mean(),
            mean_loss=z.loss_bp.mean(),median_loss=z.loss_bp.median()))
        out['selection'].append(dict(group=name,n=len(z),kept=keep.sum(),coverage=keep.mean(),
            original=right.mean(),right=(keep&right).sum(),wrong=(keep&~right).sum(),
            removed_right=(~keep&right).sum(),removed_wrong=(~keep&~right).sum(),
            accuracy=right[keep].mean(),false_share=(~right[keep]).mean(),
            miss=(~keep[right]).mean(),brier_gain=((z.base_new-z.fresh)**2-
                                                 (z.full_new-z.fresh)**2).mean()))
    for name,target in [('dist_end','d60'),('full_end','d60'),('full_new','fresh')]:
        level = np.digitize(a[name],[.2,.3,.4,.5,.6])
        for j,label in enumerate(['lt20','20_30','30_40','40_50','50_60','60plus']):
            g = a[level==j]
            out['bins'].append(dict(model=name,band=label,n=len(g),forecast=g[name].mean(),
                                    right=g[target].sum(),rate=g[target].mean()))


def execution(a,m,cash,out):
    times = (a.i.to_numpy()+1)*5
    s = a.side.to_numpy()
    for kind,delay,h in [('original',1,45),('original',1,60),('fresh',0,30),
                         ('fresh',1,30),('fresh',5,30)]:
        start = times+delay+(31 if kind=='fresh' else 0)
        end = start+h
        x = m[start,0] if delay else m[start-1,3]
        y = m[end-1,3]
        gross = 1e4*s*(y/x-1)
        next_settlement = (start//480+1)*480
        cross = next_settlement<=end
        fund = np.zeros(len(a))
        fund[cross] = -1e4*s[cross]*cash[next_settlement[cross]//5]/x[cross]
        assert np.isfinite(fund).all()
        base = net(x,y,s,5,2)+fund
        stress = net(x,y,s,10,5)+fund
        if delay==1:
            np.testing.assert_array_equal(gross>0,a['fresh' if kind=='fresh' else f'd{h}'])
            a[f'{kind}{h}_net'] = base
        groups = [('all',s!=0),('long',s==1),('short',s==-1)]
        groups += [(band,(a.band==band).to_numpy()) for band in LEVELS]
        if kind=='fresh':
            groups += [('keep',(a.choice!=0).to_numpy()),('watch',(a.choice==0).to_numpy())]
        for name,mask in groups:
            mean = lambda v: v[mask].mean() if mask.any() else np.nan
            out['costs'].append(dict(origin=kind,wait=delay,hold=h,group=name,n=mask.sum(),
                right=(gross[mask]>0).sum(),accuracy=mean(gross>0),gross=mean(gross),
                crossings=cross[mask].sum(),funding=mean(fund),net=mean(base),
                stress=mean(stress),positive=(base[mask]>0).sum(),positive_rate=mean(base>0)))


def build(dest):
    assert __debug__
    dest.mkdir(parents=True)
    tables = defaultdict(list)
    for k in VENUES:
        b,m,q,_,_ = tape(k)
        cash = settlements(k,b)
        for track in SOURCES:
            train,allrows = cohorts(k,track,m,q)
            tr,a,coeff = fit(train,allrows)
            out = defaultdict(list)
            comparisons(a,out)
            summarize(a,out)
            execution(a,m,cash,out)
            for group,z in [('all',allrows),('correct',allrows[allrows.d30==1]),('study',a)]:
                out['cohort'].append(dict(group=group,n=len(z),d30=z.d30.sum(),d45=z.d45.sum(),
                    d60=z.d60.sum(),fresh=z.fresh.sum(),flat=(z.signed_bp==0).sum()))
            for name,frame in [('weights',coeff),('train',tr),('candidates',a),('controls',allrows),
                               *out.items()]:
                df = pd.DataFrame(frame).copy()
                df.insert(0,'track',track)
                df.insert(0,'venue',k)
                tables[name].append(df)
            print(k,track,len(tr),len(allrows),len(a),flush=True)
    for name,frames in tables.items():
        ext = '.csv.gz' if name in ['train','candidates','controls'] else '.csv'
        save(pd.concat(frames,ignore_index=True),dest/(name+ext))


if __name__=='__main__':
    build(Path(sys.argv[1]))
