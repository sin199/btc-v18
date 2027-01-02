"""Historical evaluation using unchanged B13 barrier logic."""
from freeze14 import HERE, BOX, pd, np, M, STEP, SCREEN, sys, Path
import hashlib
sys.path.insert(0,str(BOX))
import evaluate as B

DAY = 1440*M
KEY = ['period','venue','delay']
METHODS = ['B13','Price','Flow','Follow','Scout']


def history(v):
    b,c,f = B.history(v)
    base = HERE/'extend/inputs'
    q = pd.read_csv(base/f'{v}-5m.csv.gz',index_col='t')
    m = pd.read_csv(base/f'{v}-1m.csv.gz',index_col='t')
    r = pd.read_csv(base/f'{v}-funding.csv',index_col='t')
    px = pd.concat([b,q[b.columns]])
    cc = pd.concat([c,m.close])
    charges = pd.concat([f,r.rate*r.mark])
    assert (np.diff(px.index)==STEP).all() and (np.diff(cc.index)==M).all()
    np.testing.assert_array_equal(px.close,cc.loc[px.index])
    return px,cc,charges


def evaluate(g,v):
    b,c,f = history(v)
    vals = b[['open','high','low','close']].to_numpy()
    for r in g.itertuples():
        if r.period=='context' and r.t<SCREEN:
            continue
        for method in METHODS:
            s = getattr(r,method)
            if not s:
                continue
            p0 = b.index.get_loc(r.t)
            path = vals[p0+1:p0+38]
            for d in [2,5]:
                a = r.t+d*M
                row = dict(period=r.period,venue=v,t=r.t,delay=d,method=method,side=s,
                    lo=r.lo,hi=r.hi,signal_px=r.price,arrival=a,active=r.active,month=pd.Timestamp(r.t,unit='ms').strftime('%Y-%m'))
                if a>c.index[-1]:
                    yield dict(row,state='pending')
                    continue
                expired = (path[0,1]>r.hi or path[0,2]<r.lo) if d==5 else (
                    not r.lo<=c.at[a-M]<=r.hi or not r.lo<=c.at[a]<=r.hi)
                if expired:
                    yield dict(row,state='expired',first=0,lead=-1,strict=0,correct30=0)
                    continue
                p = c.at[a]
                row.update(B.simulate(path,p,s,r.lo,r.hi,d),entry=p)
                k = row.pop('idx')
                if a+30*M<=c.index[-1]:
                    row['correct30']=int(s*(c.at[a+30*M]-p)>0)
                if k>=0:
                    end=r.t+(k+1)*STEP
                    due=(a//B.SLOT+1)*B.SLOT
                    charge=s*f.at[due]*1e4/p if due<=end else 0.
                    row.update(closed=end,charge=charge,net=B.amount(p,row['exit'],s,5,2)-charge,
                               stress=B.amount(p,row['exit'],s,10,5)-charge)
                yield row


def paired(x,y,days):
    a,b = [q.set_index('t').sort_index() for q in (x,y)]
    np.testing.assert_array_equal(a.index,b.index)
    np.testing.assert_allclose(a.entry,b.entry,equal_nan=True)
    mask = a.entry.notna()
    changes = dict(flips=(a.side!=b.side).sum(),corrected=(a.correct30>b.correct30).sum(),
        damaged=(a.correct30<b.correct30).sum(),gain=(a.strict>b.strict).sum(),
        lost=(a.strict<b.strict).sum(),stop_change=a.state.eq('stop').sum()-b.state.eq('stop').sum())
    # Paired daily totals including zero-alert days. Recompute ratios in each draw.
    rng = np.random.default_rng(1402)
    draw = rng.integers(len(days),size=(3000,len(days)))
    def total(z):
        return z.astype(float).groupby(a.index//DAY).sum().reindex(days,fill_value=0).values[draw].sum(1)
    for name in ('net','stress','correct30','strict'):
        delta = a[name]-b[name]
        eligible = a.strict.notna() if name=="strict" else mask
        n = total(eligible)
        vals = total(delta.where(eligible))[n>0]/n[n>0]
        changes[name+'_diff'] = delta[eligible].mean()
        changes[name+'_lo'],changes[name+'_hi'] = np.quantile(vals,[.025,.975])
    return changes


def scout(q,base):
    t = np.sort(base.t.to_numpy())
    a = q[~q.t.isin(t)]
    j = np.searchsorted(t,a.t)
    ahead = np.r_[t,np.iinfo('int64').max][j]-a.t
    k = ahead<=120*M
    return dict(added=len(a),removed=(~base.t.isin(q.t)).sum(),same=len(q)-len(a),
                added_success=a.strict.sum(),added_stop=a.state.eq('stop').sum(),
                added_expired=a.state.eq('expired').sum(),earlier=k.sum(),
                earlier_success=a.strict[k].sum(),earlier_median=ahead[k].median()/M)


def save(df,path):
    if path.suffix=='.gz':
        df.to_csv(path,index=False,compression={'method':'gzip','mtime':0})
    else:
        df.to_csv(path,index=False,float_format='%.9f')


def run(dst):
    dst.mkdir(parents=True,exist_ok=True)
    for line in (HERE/'LOCK.sha256').read_text().splitlines():
        digest,name=line.split()
        assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==digest,name
    grid=pd.read_csv(HERE/'locked.csv.gz',float_precision='round_trip')
    raw=pd.DataFrame([r for v,g in grid.groupby('venue') for r in evaluate(g,v)])
    raw['local']=pd.to_datetime(raw.t+480*M,unit='ms').dt.strftime('%Y-%m-%d %H:%M')
    f=raw[raw.period!='context'].copy()
    save(f,dst/'ledger.csv.gz')
    save(raw[(raw.t>=SCREEN)&(raw.delay==5)],dst/'examples.csv')
    summary,paired_rows,cadence,months=[],[],[],[]
    for (p,v),g in grid[grid.period!='context'].groupby(['period','venue']):
        for d in (2,5):
            tag=dict(period=p,venue=v,delay=d)
            rows=f[(f.period==p)&(f.venue==v)&(f.delay==d)]
            sets={m:rows[rows.method==m] for m in METHODS}
            for m,r in sets.items():
                counts=B.report(r) if len(r) else dict(alerts=0,entries=0)
                summary.append(dict(tag,method=m,slots=len(g),**counts))
                for mo,u in r.groupby('month'):
                    months.append(dict(tag,method=m,month=mo,**B.report(u)))
            if len(sets['Flow']):
                for base in ('B13','Price','Follow'):
                    paired_rows.append(dict(tag,baseline=base,**paired(sets['Flow'],sets[base],np.unique(g.t//DAY))))
            cadence.append(dict(tag,**scout(sets['Scout'],sets['B13'])))
    for name,rows in [('summary',summary),('changes',paired_rows),('scout',cadence),('monthly',months)]:
        save(pd.DataFrame(rows),dst/(name+'.csv'))


if __name__=='__main__':
    run(Path(sys.argv[1]) if len(sys.argv)>1 else HERE/'results')
