"""Independent checks of every raw trade pair, label, cost, summary and resampled main comparison."""
from clocks import ROOT,BASE,Path,sys,pd,np,read,verify,oi
from audit_approach import prior
from collections import Counter
from datetime import datetime,timezone

SLOT = 28800000
FILES = ROOT/'results'
TAGS = {'main':['first','second'],**{x:[x] for x in ['first','second','early','recent','extra']}}


def quotes(q):
    quotes = {}
    for folder in [ROOT/'ticks',BASE/'trades',BASE/'price_trades']:
        raw = read(folder/'prints.csv')
        manifest = read(folder/'sources.csv')
        assert manifest.sha256.str.fullmatch('[a-f0-9]{64}').all()
        assert Counter(datetime.fromtimestamp(x/1000,timezone.utc).date().isoformat() for x in raw.due)==manifest.set_index('date').lookups.to_dict()
        for v in raw.itertuples():
            assert v.before_id+1==v.id and v.before_ms<v.due<=v.ms and v.due not in quotes
            quotes[v.due] = v.ms,v.px
    assert len(quotes)==len(q)*2
    return quotes


def audit_market(q):
    prices = quotes(q)
    result = []
    early = read(ROOT.parent/'timing/data/funding.csv').query("venue=='bn'")
    for y,g in q.groupby('year'):
        b,m,_,_ = oi.market('bn',y)
        if y==2023:
            closing = dict(zip(b.t,b.close))
            flows = {item.stamp:item.rate*closing[item.stamp] for item in early.itertuples()
                     if item.stamp in closing and abs(item.stamp-item.time_ms)<=1000}
        elif y==1222:
            flows = {}
            for folder in ('receipt-extension','delay-attribution'):
                for item in read(ROOT.parent/folder/'data/funding.csv').query("venue=='bn'").itertuples():
                    flows[item.stamp] = item.rate*item.mark
        else:
            flows = prior.cash('bn',y,b)
        origin = b.t.iat[0]-300000
        err = 0
        for x in g.itertuples():
            start = x.t+x.delay*1000
            finish = start+900000
            t0,p = prices[start]
            t1,z = prices[finish]
            assert (x.entry_ms,x.entry_px,x.exit_ms,x.exit_px)==(t0,p,t1,z)
            ok = True
            for target,ts,px in [(start,t0,p),(finish,t1,z)]:
                k = (ts-origin)//60000
                ok &= ts-target<=5000 and ts//60000==target//60000 and m[k,2]<=px<=m[k,1]
            assert x.unavailable!=ok
            assert x.true_side==(int(z>p)-int(z<p) if ok else 0)
            assert x.right==(x.side==x.true_side)
            k = (x.t-origin)//60000
            assert x.fade==(1 if m[k-5,0]>m[k-1,3] else -1)
            if ok:
                next_slot = (t0//SLOT+1)*SLOT
                charge = flows[next_slot] if next_slot<=t1 else 0
                fund = x.side*charge*1.e8/p
                gross = x.side*(z/p-1)*1.e4
                err = max(err,abs(x.gross-gross),abs(x.fund-fund),
                          abs(x.net-(gross-fund-7*(1+z/p))),abs(x.stress-(gross-fund-15*(1+z/p))))
        assert err<1.e-8
        result.append(dict(year=y,rows=len(g),missing=g.unavailable.sum(),payments=g.fund_event.sum(),max_error_bp=err))
    return result


def check_row(r,f):
    direction = f[r.method].values
    actual = f.true_side.values
    orig = f.side.values
    hit = direction==actual
    assert (len(f),hit.sum(),sum(direction!=orig),sum(hit&(orig!=actual)),sum(~hit&(orig==actual)))==(
        r.n,r.right,r.switched,r.fixed,r.spoiled)
    assert r.continuation==sum(orig==-actual) and r.missed==sum((orig==-actual)&~hit)
    assert r.repeat==len(f)-len(set(zip(f.day,direction)))
    assert r.right==r.original+r.fixed-r.spoiled
    valid = ~f.unavailable.values
    if valid.any():
        ratio = f.exit_px.values/f.entry_px.values
        delta = direction*((ratio-1)*10000-orig*f.fund.values)
        v = delta-7*(1+ratio)
        stress = delta-15*(1+ratio)
        assert sum(v>0)==r.positive
        np.testing.assert_allclose([r.net,r.stress],[v[valid].mean(),stress[valid].mean()],atol=1.e-8,rtol=0)


def verify_tables(q):
    summary = read(FILES/'summary.csv')
    blocks = read(FILES/'blocks.csv')
    by_clock = {(k,d):q[q[k]&(q.delay==d)] for k in ['price20','f20'] for d in (15,89)}
    for r in summary.itertuples():
        a = by_clock[r.clock,r.delay]
        f = a[a.period.isin(TAGS[r.period])]
        check_row(r,f if not r.side else f[f[r.method]==r.side])
    for r in blocks.itertuples():
        a = by_clock[r.clock,r.delay]
        check_row(r,a[(a.period==r.period)&(a.block==r.block)])
    overlap = read(FILES/'overlap.csv')
    for r in overlap.itertuples():
        a = by_clock[r.clock,r.delay]
        f = a[a.period.isin(TAGS[r.period])]
        other = by_clock['price20' if r.clock=='f20' else 'f20',r.delay]
        z = f[f.t.isin(other.t)==r.shared]
        if r.original_side:
            z = z[z.side==r.original_side]
        assert len(z)==r.n and sum(z.right)==r.right
    print('tables',len(summary),len(blocks),len(overlap),flush=True)
    interval = read(FILES/'paired.csv')
    for (clock,d),group in interval.groupby(['clock','delay']):
        a = by_clock[clock,d]
        a = a[a.period.isin(TAGS['main'])]
        w = ((a.t.to_numpy()-300000-1726531200000)//604800000).astype(int)
        columns = []
        for r in group.itertuples():
            mask = np.ones(len(a),bool) if not r.side else a[r.method].values==r.side
            pos = (a[r.method]==a.true_side).to_numpy().astype(int)
            cols = [np.ones(len(a),int),pos]
            cols.extend(pos-(a[key]==a.true_side).values.astype(int) for key in ['original','price','fade'])
            week = np.zeros((104,5))
            np.add.at(week,w[mask],np.column_stack(cols)[mask])
            columns.append(week)
        matrix = np.stack(columns,axis=1)
        rng = np.random.default_rng(2321)
        arr = np.vstack([matrix[rng.integers(104,size=(100,104))].sum(1) for _ in range(100)])
        for k,name in enumerate(['accuracy','vs_original','vs_price','vs_fade'],1):
            assert (arr[:,:,0]>0).all()
            bounds = np.percentile(arr[:,:,k]/arr[:,:,0],[2.5,97.5],axis=0).T
            np.testing.assert_allclose(bounds,group[[name+'_lo',name+'_hi']],atol=1.e-12,rtol=0)
    print('intervals',len(interval))


if __name__=='__main__':
    verify('LOCK','INDEX','SOURCES','DECISIONS','TREES','RESULTS')
    q = read(FILES/'ledger.csv')
    frozen = read(ROOT/'trees/decisions.csv')
    for d in [15,89]:
        subset = q.loc[q.delay==d,frozen.columns].reset_index(drop=True)
        pd.testing.assert_frame_equal(frozen,subset,check_exact=True)
    report = pd.DataFrame(audit_market(q))
    print(report.to_string(index=False),flush=True)
    verify_tables(q)
    report.to_csv(Path(sys.argv[1]),index=False)
