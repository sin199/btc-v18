"""Separate bar-by-bar computation for proxy answers and replacement totals."""
from collections import defaultdict
from audit_clock import ROOT,PERIODS,read,pd,np,oi,Path,sys,check,ProcessPoolExecutor
from dual import BASE

NAMES = ['missing','hit5','right','flat','hit30','sustained','first_right','first_wrong','quiet','ambiguous','fade5']


def labels(k):
    frozen = read(ROOT/'locked/candidates.csv.gz')
    alerts = read(ROOT/'supplement/balanced.csv')
    old = read(BASE/'locked/calls.csv.gz')
    balanced = set(alerts[alerts.venue==k].t)
    price = set(old[(old.venue==k)&old.price20].t)
    rows = []
    for y,g in frozen[(frozen.venue==k)&(frozen.year!=2023)].groupby('year'):
        b,m,v,_ = oi.market(k,y)
        for r in g.itertuples():
            assert r.t==b.t.iat[r.j]
            for d in [89,15]:
                info = [y,(r.j-79200)//25920,r.route,r.side,d,r.dual,r.R,r.C,r.t in price,r.t in balanced,True]
                if not v[r.j]:
                    rows.append(info+[True]+[False]*10)
                    continue
                i = ((r.t+1000*d+59999)//60000-b.t.iat[0]//60000)+5
                start = int(m[i,0])
                path = m[i:i+30]
                last = path[:,3].astype('int64')-start
                signed = last*r.side
                fade = (-1 if b.close.iat[r.j]>=b.open.iat[r.j] else 1)*last[14]>0
                event = 'quiet'
                high,low = (start*501+499)//500,start*499//500
                for row in path:
                    up,dn = row[1]>=high,row[2]<=low
                    if up or dn:
                        event = 'ambiguous' if up and dn else 'right' if up==(r.side==1) else 'wrong'
                        break
                rows.append(info+[False,signed[4]>0,signed[14]>0,last[14]==0,signed[29]>0,
                                  (signed>0).sum()>=16 and signed[14]>0,
                                  *[event==key for key in ('right','wrong','quiet','ambiguous')],fade])
    columns = 'year section route side delay dual R C price20 balanced all'.split()+NAMES
    a = pd.DataFrame(rows,columns=columns)
    stats = read(ROOT/'proxy/summary.csv')
    count = 0
    for r in stats[stats.venue==k].itertuples():
        pool = a[(a.delay==r.delay)&a.year.isin(PERIODS[r.period])]
        if r.side:
            pool = pool[pool.side==r.side]
        if r.method in ['R','price20','C']:
            pool = pool[pool.route==('C' if r.method=='C' else 'R')]
        g = pool[pool[r.method]]
        assert (len(g),len(pool))==(r.n,r.pool)
        assert (pool.right.sum()-g.right.sum(),pool.sustained.sum()-g.sustained.sum())==(r.missed_right,r.missed_sustained)
        for name in NAMES:
            assert sum(g[name])==getattr(r,name)
        groups = ['year','section','side','route']
        tot = pool.groupby(groups).right.mean()
        num = g.groupby(groups).size()
        matched = (num*tot.loc[num.index]).sum()/len(g) if len(g) else np.nan
        np.testing.assert_allclose([r.accuracy,r.matched],[g.right.mean(),matched],rtol=0,atol=1e-12)
        count += 1
    diag = read(ROOT/'diagnostics/cells.csv')
    effects = read(ROOT/'diagnostics/effects.csv')
    n = 0
    for (p,s),z in diag[diag.venue==k].groupby(['period','side']):
        g = z.set_index('cell')
        ref = stats[(stats.venue==k)&(stats.period==p)&(stats.side==s)&(stats.delay==89)].set_index('method')
        for cell,name in [('x000','price20'),('x111','R')]:
            assert g.loc[cell,'n']==ref.loc[name,'n'] and g.loc[cell,'right']==ref.loc[name,'right']
        assert (g.n==g.at['x000','n']+g.added-g.dropped).all()
        assert (g.right==g.at['x000','right']+g.added_hits-g.dropped_hits).all()
        np.testing.assert_allclose(g.accuracy,g.right/g.n,rtol=0,atol=1e-12)
        for i,factor in enumerate(['extended','only_hit','drop_readiness']):
            row = effects[(effects.venue==k)&(effects.period==p)&(effects.side==s)&(effects.factor==factor)].iloc[0]
            delta = np.diff(g.sort_index().accuracy.to_numpy().reshape(2,2,2),axis=i)
            np.testing.assert_allclose([row['mean'],row.minimum,row.maximum],[delta.mean(),delta.min(),delta.max()],
                                       rtol=0,atol=1e-12)
        n += len(g)
    return dict(venue=k,observations=len(a),proxy_rows=count,diagnostic_rows=n)


if __name__=='__main__':
    check('LOCK','BALANCED','PROXY','FACTORS')
    with ProcessPoolExecutor(2) as pool:
        t = pd.DataFrame(pool.map(labels,['bn','okx']))
    t.to_csv(Path(sys.argv[1]),index=False)
    print(t)
