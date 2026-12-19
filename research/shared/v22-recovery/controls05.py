"""Post-result diagnostics. No model changes. Each comparison uses the frozen cohort."""
from pathlib import Path
import sys
from scipy.special import ndtr
from sklearn.linear_model import LogisticRegression
from recovery import np,pd,VENUES,SOURCES,D,CUT,N,tape,read,save,PREV


def raw_distance(tr,te):
    def design(a):
        return np.column_stack([a.side,np.log1p(a.loss_bp)])
    x = design(tr)
    mu,sd = x.mean(0),x.std(0)
    std = lambda v: np.clip((v-mu)/sd,-5,5)
    model = LogisticRegression(C=.03,max_iter=1000,tol=1e-9)
    model.fit(std(x),tr.d60)
    assert model.n_iter_[0]<1000
    return model.predict_proba(std(design(te)))[:,1]


def reference_grid(m,k,track):
    # The earliest possible match has i=CUT-28*D, inside the frozen calls archive.
    j = np.arange(CUT-28*D,N-12)
    f = read(PREV/f'inputs/{k}-{track}.csv')
    j = j[~np.isin(j,f.i)]
    t = 5*(j+1)
    x,y = m[t+1,0],m[t+30,3]
    log = np.log(m[t[:,None]+np.arange(-30,31),3])
    unit = np.maximum(1.,10000*np.linalg.norm(np.diff(log,axis=1),axis=1)/np.sqrt(2))
    return dict(j=j,t=t,slot=((j+1)%D)//72,x=x,y=y,unit=unit,
                distance=np.log1p(abs(y/x-1)*10000/unit))


def neighbors(m,a,ref):
    j = ref['j']
    points = []
    for row in a.itertuples():
        s = row.side
        eligible = ((j>=row.i-28*D)&(5*(row.i-j)>62)&(ref['slot']==((row.i+1)%D)//72)
                    &(s*(ref['y']-ref['x'])<=0))
        idx = np.flatnonzero(eligible)
        gap = np.hypot(ref['distance'][idx]-row.log_dist,
                       np.log(ref['unit'][idx])-np.log(row.unit_bp))
        keep = np.argsort(gap,kind='stable')[:20]
        take = idx[keep]
        t = ref['t'][take]
        points.append(pd.DataFrame(dict(i=row.i,side=s,control=j[take],
            lag_minutes=5*(row.i-j[take]),gap=gap[keep],control_dist=np.expm1(ref['distance'][take]),
            control_unit=ref['unit'][take],d60=(s*(m[t+60,3]-ref['x'][take])>0).astype(int),
            fresh=(s*(m[t+61,3]-m[t+32,0])>0).astype(int))))
    return pd.concat(points,ignore_index=True)


def run(src,dest):
    assert __debug__
    dest.mkdir(parents=True)
    tr,te = [read(src/(name+'.csv.gz')) for name in ['train','candidates']]
    pairs,ledger,rows,checks = [],[],[],[]
    seeds = np.random.default_rng(2205).integers(90,size=(10000,13))
    draw = ((seeds[:,:,None]+np.arange(7))%90).reshape(len(seeds),-1)[:,:90]
    for k in VENUES:
        _,m,_,_,_ = tape(k)
        for track in SOURCES:
            key = dict(venue=k,track=track)
            subset = lambda df: df[(df.venue==k)&(df.track==track)].reset_index(drop=True)
            train,a = subset(tr),subset(te)
            a['raw'] = raw_distance(train,a)
            a['normal'] = ndtr(-np.abs(np.log(a.entry/a.close30))*10000/a.unit_bp)
            a['touch'] = 2*a.normal
            match = neighbors(m,a,reference_grid(m,k,track))
            pairs.append(match.assign(**key))
            g = match.groupby('i')
            count = g.size()
            assert count.max()<=20 and not match.duplicated(['i','control']).any()
            a['n_ref'] = a.i.map(count).fillna(0).astype(int)
            for y in ['d60','fresh']:
                a['match_'+y] = a.i.map(g[y].mean()).where(a.n_ref==20)
            checks.append(dict(**key,n=len(a),missing=(a.n_ref<20).sum(),entries=len(match),
                distinct=match.control.nunique(),max_reuse=match.control.value_counts().max(),
                first_i=match.control.min(),last_i=match.control.max(),min_lag=match.lag_minutes.min(),
                max_lag=match.lag_minutes.max(),median_gap=match.gap.median(),
                p95_gap=match.gap.quantile(.95)))
            ledger.append(a[['venue','track','i','raw','normal','touch','n_ref','match_d60','match_fresh']])
            for model,target in [('raw','d60'),('normal','d60'),('touch','ever'),
                                 ('match_d60','d60'),('match_fresh','fresh')]:
                v = a[a[model].notna()]
                days = (v.i.to_numpy()-CUT)//D
                def total(w):
                    return np.bincount(days,weights=w,minlength=90)[draw].sum(1)
                brier = (v[model]-v[target])**2
                kind = 'rate_minus_control'
                delta = v[target]-v[model]
                if model in ['raw','normal']:
                    kind = 'control_loss_minus_distance_loss'
                    delta = brier-(v.dist_end-v.d60)**2
                denom = total(np.ones(len(days)))
                assert denom.min()>0
                lo,hi = np.quantile(total(delta)/denom,[.025,.975])
                rows.append(dict(**key,model=model,target=target,n=len(v),rate=v[target].mean(),
                    control=v[model].mean(),brier=brier.mean(),measure=kind,delta=delta.mean(),lo=lo,hi=hi))
            print(k,track,len(match),flush=True)
    for name,data in [('comparison.csv',pd.DataFrame(rows)),('checks.csv',pd.DataFrame(checks)),
                      ('points.csv.gz',pd.concat(ledger)),('pairs.csv.gz',pd.concat(pairs))]:
        save(data,dest/name)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
