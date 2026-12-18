"""Paired probability evaluation. Positive gain means lower squared error."""
from functools import lru_cache
from model11 import D, BANDS, np


@lru_cache(maxsize=4)
def samples(days):
    rng = np.random.default_rng(191111)
    start = rng.integers(days,size=(10000,(days+6)//7,1))
    draw = (start+np.arange(7))%days
    ix = draw.reshape(10000,-1)[:,:days]+np.arange(10000)[:,None]*days
    return np.bincount(ix.ravel(),minlength=10000*days).reshape(-1,days).astype(float)


def paired(delta,j,days):
    n = np.bincount(j,minlength=days)
    total = np.bincount(j,weights=delta,minlength=days)
    weights = samples(days)
    den = weights@n
    good = den>0
    assert good.sum()>=9900
    draws = (weights@total)[good]/den[good]
    return np.quantile(draws,[.00625,.99375])


def score(table,meta,series,y):
    start,stop = BANDS[meta['period']]
    daily = stop-start
    if daily<30:
        return
    pairs = [('Vol','Mean'),('Shape','Vol'),('Shape','Mean'),
             ('Flow','Matched'),('Flow','Mean'),('OI','NoOI'),('OI','Mean')]
    for name,base in pairs:
        if name not in series or (name=='OI' and meta['period']!='main'):
            continue
        x = series[name].loc[start*D:stop*D-13]
        ref = series[base].reindex(x.index) if base!='Mean' else None
        for target in ('a','d'):
            if target=='a' and base=='Mean' and name!='Vol':
                continue
            key = 'p'+target
            pred = x[key].to_numpy()
            if base=='Mean':
                old = x['mean'].to_numpy() if target=='a' else np.full(len(x),.5)
            else:
                old = ref[key].to_numpy()
                np.testing.assert_array_equal(np.isfinite(old),np.isfinite(pred))
            truth = y.loc[x.index,target].to_numpy()
            groups = dict(all=np.ones(len(x),bool),quiet=y.loc[x.index,'quiet'].to_numpy())
            if target=='d':
                groups['realized50'] = y.loc[x.index,'a'].to_numpy()==1
            for group,condition in groups.items():
                mask = condition & np.isfinite(pred) & np.isfinite(truth)
                i = x.index.to_numpy()[mask]
                p,r,t = pred[mask],old[mask],truth[mask]
                first,second = (r-t)**2,(p-t)**2
                delta = first-second
                j = i//D-start
                low,high = paired(delta,j,daily)
                ident = dict(**meta,model=name,ref=base,target=target,group=group)
                splits = []
                for split,vec in [('offset',i%12),('fold',x.day.to_numpy()[mask])]:
                    vals = []
                    for v in np.unique(vec):
                        h = vec==v
                        vals.append(delta[h].mean())
                        table['breakdown'].append(dict(**ident,split=split,value=v,n=h.sum(),
                            observed=t[h].mean(),prediction=p[h].mean(),gain=vals[-1]))
                    splits.extend([len(vals),int((np.array(vals)>0).sum())])
                table['paired'].append(dict(**ident,grid=condition.sum(),n=len(t),observed=t.mean(),
                    prediction=p.mean(),brier_ref=first.mean(),brier=second.mean(),gain=delta.mean(),
                    low=low,high=high,offsets=splits[0],better_offsets=splits[1],folds=splits[2],
                    better_folds=splits[3],dir_correct=(np.sign(p-.5)*(t-.5)>0).mean()
                    if target=='d' else np.nan))
                if target=='a':
                    bins = np.array([0,.025,.05,.1,.2,.3,.5,.75,1.00000001])
                    for left,right in zip(bins,bins[1:]):
                        use = (p>=left)&(p<right)
                        if use.any():
                            table['calibration'].append(dict(**ident,left=left,right=min(1,right),
                                n=use.sum(),prediction=p[use].mean(),observed=t[use].mean()))
