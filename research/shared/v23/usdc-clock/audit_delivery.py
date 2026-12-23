"""Reconstruct all three delayed comparisons independently from adjacent trade brackets."""
import csv
from statistics import median
from clock_usdc import HERE,read,check,np,pd,sys,Path,MIN,BEGIN
from reach_data import market


def brackets(tag):
    with (HERE/tag/'prints.csv').open() as f:
        table = {}
        for r in csv.DictReader(f):
            t,prev_id,prev,prev_px,j,ms,px = [int(x) for x in r.values()]
            assert j==prev_id+1 and prev<t<=ms and prev_px>0 and px>0 and t not in table
            table[t] = (ms,px)
    manifest = read(HERE/tag/'sources.csv')
    dates = pd.Series([str(pd.Timestamp(t,unit='ms').date()) for t in table])
    assert dates.value_counts().to_dict()==manifest.set_index('date').lookups.to_dict()
    assert manifest.sha256.str.fullmatch('[a-f0-9]{64}').all()
    return table


def reprice(r,m,base,lookup):
    start = r.t+1000*r.delay
    ix = (r.t-base)//MIN
    prices,waits = [],[]
    priced = not r.missing
    for due in (start,start+15*MIN):
        when,price = lookup[due]
        idx = (when-base)//MIN
        assert int(m[idx,2])<=price<=int(m[idx,1])
        prices.append(price)
        waits.append(when-due)
        priced &= when-due<=5000 and when//MIN==due//MIN
    change = prices[1]-prices[0]
    right = priced and r.side*change>0
    fade_sign = -1 if m[ix-1,3]>=m[ix-5,0] else 1
    assert not r.bad_prior5
    fade = priced and fade_sign*change>0
    assert not priced or (not r.certain or right) and (r.possible or not right)
    return dict(clock=r.clock,t=r.t,delay=r.delay,period=r.period,side=r.side,
                entry_px=prices[0],exit_px=prices[1],entry_wait=waits[0],exit_wait=waits[1],
                unpriced=not priced,print_flat=priced and not change,
                print_hit=right,print_fade=fade,right=r.right,
                lost=r.right and not right,gained=right and not r.right)


def summarize(a):
    rows = []
    for period,labels in [('main',['first','second']),('first',['first']),('second',['second']),
                          ('recent',['recent']),('extra',['extra'])]:
        for clock in ('native','mirror','reference'):
            z = a[(a.clock==clock)&a.period.isin(labels)]
            for delay in (15,89):
                for side in (0,-1,1):
                    f = z[z.delay==delay]
                    if side:
                        f = f[f.side==side]
                    g = f[~f.unpriced]
                    rows.append(dict(period=period,clock=clock,delay=delay,side=side,n=len(f),
                        priced=len(g),late_entry=sum(f.entry_wait>5000),late_exit=sum(f.exit_wait>5000),
                        proxy=int(f.right.sum()),proxy_priced=int(g.right.sum()),hit=int(g.print_hit.sum()),
                        fade=int(g.print_fade.sum()),lost_priced=int(g.lost.sum()),gain_priced=int(g.gained.sum()),
                        both_hit=int((g.print_hit&g.print_fade).sum()),
                        model_only=int((g.print_hit&~g.print_fade).sum()),
                        fade_only=int((~g.print_hit&g.print_fade).sum()),
                        conditional=g.print_hit.mean(),all_rate=f.print_hit.mean(),
                        wait_ms=median(f.entry_wait) if len(f) else np.nan))
    return pd.DataFrame(rows)



def descriptive(a):
    # Additional uncertainty display only, without a selection rule.
    start = pd.Timestamp('2024-09-17',tz='UTC').value//1000000
    indices = np.random.default_rng(2380).integers(104,size=(10000,104))
    values = []
    for (clock,delay),g in a[a.period.isin(['first','second'])].groupby(['clock','delay']):
        for side in (0,1,-1):
            f = g[g.side==side] if side else g
            buckets = np.zeros((104,3),dtype=np.int32)
            for r in f.itertuples():
                buckets[(r.t-start-1)//604800000] += [1,r.print_hit,r.print_fade]
            n,w,b = buckets[indices].sum(axis=1).T
            ok = n>0
            lo,hi = np.quantile(w[ok]/n[ok],[.025,.975])
            left,right = np.quantile((w[ok]-b[ok])/n[ok],[.025,.975])
            values.append(dict(clock=clock,delay=delay,side=side,draws=ok.sum(),
                               accuracy=f.print_hit.mean(),low=lo,high=hi,
                               diff=f.print_hit.mean()-f.print_fade.mean(),diff_low=left,diff_high=right))
    return pd.DataFrame(values)


def run(out):
    check('DATA','LOCK','GRADE','RESULTS','PRINTS','RECEIPT','REFERENCE')
    q = read(HERE/'graded/ledger.csv.gz')
    rows = []
    pairs = {'prints':('native','mirror'),'reference':('reference',)}
    for tag,clocks in pairs.items():
        table = brackets(tag)
        scope = q[q.target&q.clock.isin(clocks)]
        assert set(table)=={r.t+1000*r.delay+k*MIN for r in scope.itertuples() for k in [0,15]}
        if tag=='prints':
            one = np.load(HERE/'data/bars.npz')['one']
            rows.extend(reprice(r,one,BEGIN,table) for r in scope.itertuples())
        else:
            for key,y in [('first',2024),('second',2025),('recent',2026)]:
                b,m,_,_ = market('bn',y)
                rows.extend(reprice(r,m,b.t.iat[0]-300000,table) for r in scope[scope.period==key].itertuples())
    a = pd.DataFrame(rows).sort_values(['clock','delay','t'])
    assert len(a)==sum(q.target&(q.clock!='stale'))
    ix = ['clock','delay','t']
    published = read(HERE/'receipt/events.csv').set_index(ix).sort_index()
    observed = a[a.clock!='reference'].set_index(ix)
    pd.testing.assert_frame_equal(observed,published[observed.columns],check_exact=True)
    # Second USDT calculation joins each receipt to its two raw rows without using the scalar logic.
    g = a[a.clock=='reference']
    raw = read(HERE/'reference/prints.csv').set_index('due')
    due = g.t+g.delay*1000
    end = due+900000
    lhs,rhs = raw.loc[due],raw.loc[end]
    ok = ((lhs.ms.values-due)<=5000)&((rhs.ms.values-end)<=5000)
    assert (due%60000<55000).all()
    assert np.array_equal(ok,~g.unpriced)
    assert np.array_equal(g.print_hit,ok&((lhs.px.values-rhs.px.values)*g.side<0))
    summary = summarize(a)
    for r in summary.itertuples():
        assert r.hit==r.both_hit+r.model_only and r.fade==r.both_hit+r.fade_only
        assert r.hit==r.proxy_priced-r.lost_priced+r.gain_priced and r.hit<=r.priced<=r.n
    out.mkdir(exist_ok=False)
    descriptive(a).to_csv(out/'uncertainty.csv',index=False)
    a.to_csv(out/'events.csv',index=False)
    summary.to_csv(out/'summary.csv',index=False)
    print(summary.query("period in ['main','recent'] and side==0").round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
