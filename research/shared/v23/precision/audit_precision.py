"""Check temporal separation, logistic fits, selection and retained-alert estimates."""
from collections import defaultdict
import json
from pathlib import Path
import sys

from scipy.special import expit
from lock_precision import HERE,KEY,FIELDS,DAY,HOUR,Z,pin,read,np,pd,all_inputs


def close(a,b,tol=1e-9):
    np.testing.assert_allclose(a,b,atol=tol,rtol=0,equal_nan=True)


def cutoff(values):
    if not len(values):
        return 1.
    q=np.sort(values)
    n=.75*(len(q)-1)
    i=int(n)
    w=n-i
    return max(.52,float(q[i]*(1-w)+q[min(i+1,len(q)-1)]*w))


def decisions(f,actions,models,grids,variant):
    rows=[]
    for model in models:
        k=model['venue']
        a=f[f.venue==k].reset_index(drop=True)
        q=actions[(actions.venue==k)&(actions.block==model['t0'])]
        te=a[a.t.between(model['t0'],model['t0']+30*DAY-1)]
        pd.testing.assert_frame_equal(q[KEY+['sample']].reset_index(drop=True),te[KEY+['sample']].reset_index(drop=True))
        cut=model['t0']
        cal=cut-120*DAY
        assert model['train_from']==cal-540*DAY
        assert model['cal_from']==cal
        fit=a[a.t.ge(cal-540*DAY)&(a.t+HOUR<cal)&a.truth.ne(0)]
        tune=a[a.t.ge(cal)&(a.t+HOUR<cut)]
        assert fit.t.max()+HOUR<cal and tune.t.max()+HOUR<cut
        close([len(fit),len(tune),fit.t.max(),tune.t.max()],
              [model['train'],model['cal'],model['last_train'],model['last_cal']])
        def arr(g):
            if variant=='change':
                return g[FIELDS].values
            return np.column_stack([[r[x]*r.dual for _,r in g.iterrows()]
                                    for x in FIELDS[:4]]+[g.hour.values*g.dual.values,g.dual.values])
        z=arr(fit)
        avg=np.sum(z,axis=0)/len(z)
        sigma=np.sqrt(np.mean((z-avg)**2,axis=0))
        scale=np.where(sigma>1e-12,sigma,1.)
        close(avg,model['mean'])
        close(scale,model['scale'])
        def features(g):
            return np.clip((arr(g)-avg)/scale,-5,5)
        def points(g):
            design=features(g)
            p=expit(design@model['weights']+model['intercept'])
            return (np.sign(p-.5),np.maximum(1-p,p)) if variant=='change' else (g.dual.to_numpy(),p)
        fit_z=features(fit)
        target=fit.truth.gt(0) if variant=='change' else fit.truth.eq(fit.dual)
        resid=expit(fit_z@model['weights']+model['intercept'])-target
        gradient=(fit_z.T@resid+np.array(model['weights'])/.05)/len(fit)
        err=max(abs(gradient).max(),abs(resid.mean()))
        assert err<1e-6
        direction,conf=points(tune)
        actual=tune.truth.to_numpy()
        thresholds={}
        for s in (1,-1):
            limit=cutoff(conf[direction==s])
            member=(direction==s)&(conf>=limit)
            n=int(sum(member))
            hit=int(sum(actual[member]==s))
            lower=(hit+Z*Z/2-Z*np.sqrt(hit*(n-hit)/n+Z*Z/4))/(n+Z*Z) if n else np.nan
            allowed=n>=20 and hit/n>=.60 and lower>.50
            ref=grids[(grids.venue==k)&(grids.block==cut)&(grids.side==s)].iloc[0]
            close([limit,n,hit,lower],[ref.cut,ref.n,ref.right,ref.wilson])
            assert allowed==ref.enabled==model['gates'][str(s)]['enabled']
            thresholds[s]=(limit,allowed)
        sides,conf=points(te)
        np.testing.assert_array_equal(sides,q.vote)
        close(conf,q.confidence)
        high=[s!=0 and c>=thresholds[s][0] for s,c in zip(sides,conf,strict=True)]
        verified=[h and thresholds[s][1] for s,h in zip(sides,high,strict=True)]
        np.testing.assert_array_equal(high,q.high)
        np.testing.assert_array_equal(verified,q.verified)
        rows.append(dict(variant=variant,venue=k,block=cut,train=len(fit),cal=len(tune),test=len(te),
                         certified=sum(verified),max_gradient=err))
    return rows


def paired(f,table):
    for r in table.itertuples():
        q = f if not r.side else f[f.vote==r.side]
        selected=q[q[r.mode]]
        assert len(selected)==r.n
        groups=defaultdict(list)
        for row in q.itertuples():
            groups[row.week,row.vote].append((getattr(row,r.mode),row.vote*row.gross89>0,row.dual*row.gross89>0))
        arr=np.zeros((int(f.week.max()-f.week.min())+1,4))
        for (week,_),members in groups.items():
            keep,hit,base=np.array(members,dtype=int).T
            arr[week-int(f.week.min())]+=[sum(keep),keep@hit,keep@base,sum(keep)*np.mean(hit)]
        n,win,old,expect=arr.sum(axis=0)
        close([n,win,old,expect,sum(arr[:,0]>0)],[r.n,r.right,r.original_right,r.expected_right,r.active_weeks])
        if not n:
            assert pd.isna(r.acc)
            continue
        rng=np.random.default_rng(2318)
        frequency=np.zeros((10000,len(arr)),int)
        for col in rng.integers(len(arr),size=frequency.shape).T:
            frequency[np.arange(len(col)),col]+=1
        a,b,c,d=(frequency@arr).T
        good=a>0
        assert sum(good)==r.contained
        interval=np.percentile(np.c_[b[good],(b-c)[good],(b-d)[good]]/a[good,None],[2.5,97.5],axis=0)
        close(interval,[[r.lo,r.st_lo,r.ec_lo],[r.hi,r.st_hi,r.ec_hi]])
        close([win/n,(win-old)/n,(win-expect)/n],[r.acc,r.same_times_delta,r.equal_count_delta])


def evaluate_rows(f,k,sample,summary,cover):
    wave_hits=defaultdict(set)
    for r in summary.itertuples():
        amount=[]
        wave=set()
        for a in f.itertuples():
            if r.mode in ('high','verified','old_on_verified'):
                flag='verified' if r.mode=='old_on_verified' else r.mode
                if not getattr(a,flag):
                    continue
            side=a.dual if r.mode in ('old','old_on_verified') else a.vote
            if r.side and r.side!=side:
                continue
            gross=getattr(a,f'gross{r.delay}')
            asset=side*(gross-getattr(a,f'fund{r.delay}'))
            got=getattr(a,f'y{r.delay}')
            early=bool(side and side==got)
            if early:
                wave.add(a.wave_id)
            amount.append([side*gross>0,asset-getattr(a,f'fee{r.delay}'),
                           asset-getattr(a,f'stress{r.delay}'),early,got!=0,gross==0])
        z=np.array(amount).reshape(-1,6)
        vals=z.mean(axis=0) if len(z) else np.full(6,np.nan)
        close([len(z),sum(z[:,0]),vals[0],vals[1],vals[2],len(wave),sum(z[:,4]),sum(z[:,5])],
              [r.sent,r.right,r.accuracy,r.net,r.stress,r.waves,r.eligible,r.flat])
        if not r.side:
            wave_hits[r.delay,r.mode]=wave
    repo=HERE.parent
    if sample=='archive7':
        w=pd.concat([read(repo/'receipt-extension/results/members.csv.gz').query('ready'),
                     read(repo/'delay-attribution/results/new_members.csv.gz')])
    else:
        w=read(repo/'wave/results/members.csv.gz').rename(columns={'wave':'wave_id'})
        w=w[w.ready & (w.year.lt(2026) if sample=='main' else w.year.eq(2026))]
    w=w[(w.venue==k)&(w.t>=f.block.min())]
    for r in cover.itertuples():
        d=r.delay
        find=w[f'valid{d}']&(w.side.eq(r.side) if r.side else True)
        group=set(w.wave_id[find])
        prior=group&wave_hits[d,'old']
        kept=group&wave_hits[d,r.mode]
        close([len(group),len(kept),len(group-kept),len(prior),len(prior-kept),len(kept-prior)],
              [r.eligible,r.caught,r.missed,r.baseline,r.lost,r.gained])


def run(out):
    pin('ACTIONS','RESULTS','PRESERVE','PRESERVE_RESULTS')
    data=all_inputs()
    res=[]
    for variant,prefix,grades in [('change','predictions','results'),
                                  ('preserve','preserve','preserve_results')]:
        path=HERE/prefix
        model=json.loads((path/'models.json').read_text())
        actions=read(path/'actions.csv.gz')
        res.extend(decisions(data,actions,model,read(path/'calibration.csv'),variant))
        t=actions.merge(data,on=KEY+['sample'],validate='1:1')
        for (k,sample),f in t.groupby(['venue','sample'],sort=False):
            p=HERE/grades
            def scope(file):
                a=read(p/f'{file}.csv')
                return a[(a.venue==k)&(a['sample']==sample)]
            paired(f,scope('paired'))
            evaluate_rows(f,k,sample,scope('summary'),scope('coverage'))
        print(variant,'time splits, calibration, costs, measured waves and resampling checked',flush=True)
    pd.DataFrame(res).to_csv(out,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
