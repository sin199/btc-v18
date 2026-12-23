"""Minute proxy evidence, equal-frequency comparisons, and exact 16-cell attribution."""
from models import (ROOT,BASE,DUAL,base,oi,pd,np,MIN,DAY,shape,read,check,json,scores,Path,sys,
                    ProcessPoolExecutor,MASKS,EXTRA,shapley)
from freeze_policy import SLOTS,SEGMENTS,SUBSETS
from lead import matrix,FIELDS

MODES = SUBSETS+['gate','blend','recent_fit']
METRICS = FIELDS+['hit5','hit30','sustained','fade5','trend5','trend60','long','short']


def compute(k):
    q = read(ROOT/'locked/frozen.csv.gz')
    a = q[q.venue==k].copy()
    roll = read(ROOT/'rolling/clocks.csv.gz')
    extra = roll[roll.venue==k].set_index('t')
    for name in ['blend','recent_fit']:
        a[name] = a.t.isin(extra[extra[name]].index)
    h = json.loads((ROOT/'locked/models.json').read_text())[k]
    metrics = read(base.OLD/'data/metrics.csv.gz').set_index('t')
    events,context = [],[]
    for y,f in a.groupby('year'):
        x = shape(k,y,metrics).set_index('t').loc[f.t].reset_index()
        b,m,v,_ = oi.market(k,y)
        np.testing.assert_array_equal(x.j.values,f.j.values)
        f = f.reset_index(drop=True)
        j = f.j.values
        for delay in [15,89]:
            g = f.copy()
            g['delay'] = delay
            g[FIELDS] = matrix(m,v,g,delay)
            i = 5*(j+1)+(2 if delay==89 else 1)
            path = m[i[:,None]+np.arange(30),3].astype(np.int64)
            change = path-m[i,0].astype(np.int64)[:,None]
            direction = np.sign(change[:,14])*v[j]
            ok = (change*g.side.values[:,None]>0)&v[j,None]
            np.testing.assert_array_equal(ok[:,14],g.right)
            g['hit5'],g['hit30'] = ok[:,4],ok[:,29]
            g['sustained'] = g.right&(ok.sum(1)>=16)
            g['long'],g['short'] = direction>0,direction<0
            for attr,span in [('trend5',0),('trend60',11)]:
                u = np.where(b.close.values[j]>=b.open.values[j-span],1,-1)
                g[attr] = direction==u
                if span==0:
                    g['fade5'] = direction==-u
            events.append(g)
        for side in [-1,1]:
            ids = f.index[f.side==side]
            data = x.loc[ids]
            key = f.phase.iat[0]+str(side)
            heads = {i:h[key][str(i)] for i in MASKS}
            s,p = scores(data,heads)
            np.testing.assert_allclose(s[:,0],f.price_score.loc[ids],atol=1e-12,rtol=0)
            truth = events[-1].right.loc[ids].values.astype(float)
            loss = (p-truth[:,None])**2
            loss[~v[j[ids]]] = np.nan
            out = f.loc[ids,['venue','year','side','block','mask','t','ix','j']].copy()
            out[SUBSETS] = loss
            for z,col in enumerate(EXTRA):
                head = heads[1<<z]
                out[col] = (data[col].values-head['mean'][-1])/head['sd'][-1]
            context.append(out)
    return pd.concat(events),pd.concat(context)


def summarize(a):
    rows = []
    for (k,d),group in a.groupby(['venue','delay']):
        for period,ys in SEGMENTS.items():
            w = group[group.year.isin(ys)]
            for side in [0,1,-1]:
                b = w if not side else w[w.side==side]
                matched = b.groupby(['year','side',(b.block-1)//3]).right.transform('mean')
                for name in MODES:
                    if period=='spring' and name in ('blend','recent_fit'):
                        continue
                    g = b[b[name]]
                    added = g[~g.m0]
                    lost = b[b.m0&~b[name]]
                    rows.append(dict(venue=k,delay=d,period=period,side=side,method=name,n=len(g),
                        **g[METRICS].sum().to_dict(),accuracy=g.right.mean(),matched=matched[b[name]].mean(),
                        eligible=len(b),missed_right=b.right.sum()-g.right.sum(),
                        missed_sustained=b.sustained.sum()-g.sustained.sum(),missed_strict=b.strict.sum()-g.strict.sum(),
                        added=len(added),added_right=added.right.sum(),lost=len(lost),lost_right=lost.right.sum()))
    return pd.DataFrame(rows)


def attribute(results,loss):
    rows,checks = [],[]
    for (k,side),b in loss.groupby(['venue','side']):
        for p,ys in SEGMENTS.items():
            f = b[b.year.isin(ys)]
            tab = results[(results.venue==k)&(results.delay==89)&(results.period==p)&(results.side==side)]
            acc = tab.set_index('method').loc[SUBSETS].accuracy.values
            delta = shapley(acc) if np.isfinite(acc).all() else [np.nan]*4
            err = f[SUBSETS].mean().values
            marginal = shapley(err)
            for i,col in enumerate(EXTRA):
                rows.append(dict(venue=k,side=side,period=p,feature=col,n=len(f),mean_z=f[col].mean(),
                                 sd_ratio=f[col].std(ddof=0),brier_change=err[1<<i]-err[0],
                                 lift=acc[1<<i]-acc[0],marginal_acc=delta[i],marginal_brier=marginal[i]))
        for (y,mth),x in b.groupby(['year','block']):
            assert x['mask'].nunique()==1
            bits = int(x['mask'].iloc[0])
            for i,col in enumerate(EXTRA):
                change = (x['m'+str(1<<i)]-x.m0).mean()
                accepted = bool(bits&(1<<i))
                checks.append(dict(venue=k,year=y,block=mth,side=side,mask=bits,feature=col,
                                   n=x.m0.count(),allowed=accepted,delta=change,helpful=change<0,
                                   false_allow=accepted and change>=0,missed=not accepted and change<0))
    return pd.DataFrame(rows),pd.DataFrame(checks)


if __name__=='__main__':
    check('LOCK','ROLL','POLICY','ADAPT')
    with ProcessPoolExecutor(2) as pool:
        cases = list(pool.map(compute,['bn','okx']))
    a,loss = [pd.concat(items,ignore_index=True) for items in zip(*cases)]
    t = summarize(a)
    factors,decisions = attribute(t,loss)
    old = read(DUAL/'diagnostics/cells.csv')
    for r in old[old.cell.isin(['x000','x100'])].itertuples():
        p = 'tail' if r.period=='extra' else r.period
        key = 'm0' if r.cell=='x000' else 'm15'
        row = t[(t.delay==89)&(t.venue==r.venue)&(t.period==p)&(t.side==r.side)&(t.method==key)].iloc[0]
        assert (r.n,r.right)==(row.n,row.right)
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    t.to_csv(out/'summary.csv',index=False)
    factors.to_csv(out/'features.csv',index=False)
    decisions.to_csv(out/'followup.csv',index=False)
    print(t.query("period=='main' & delay==89 & side==0 & method in ['m0','m15','gate','blend','recent_fit']")[
        ['venue','method','n','right','accuracy','hit5','hit30','first_right','first_wrong','strict','joint']].round(4).to_string(index=False))
    print(factors.query("period in ['main','second'] & side==-1").round(5).to_string(index=False))
