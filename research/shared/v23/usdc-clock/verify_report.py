"""Recount published tables and independently resample the calendar in batches."""
from clock_usdc import HERE,check,read,np,pd,sys,Path,DAY

DAYS = dict(first=360,second=360,recent=90,extra=7,main=720,gaps=15)
DATA = HERE/'results'


def intervals(rows,r):
    buckets = np.zeros((104,5))
    for x in rows:
        day = (x.t-300000-1726531200000)//DAY
        buckets[day//7] += [x.target,x.target and x.right,x.target and x.fade,x.later,x.later and x.right]
    gen = np.random.default_rng(2380)
    subs = np.vstack([buckets[gen.integers(0,104,size=(200,104))].sum(axis=1) for _ in range(50)])
    n,w,b,l,h = np.vstack([buckets.sum(0),subs]).T
    with np.errstate(invalid='ignore',divide='ignore'):
        for key,arr in zip(['acc','vs_fade','vs_later'],[w/n,w/n-b/n,w/n-h/l]):
            sample = arr[1:]
            keep = sample[np.isfinite(sample)]
            assert len(keep)==getattr(r,key+'_draws')
            expect = [arr[0],*np.percentile(keep,[2.5,97.5])]
            got = [getattr(r,key+k) for k in ('','_low','_high')]
            np.testing.assert_allclose(expect,got,atol=1.e-12,rtol=0)


def run(out):
    check('DATA','LOCK','GRADE','RESULTS')
    q = read(HERE/'graded/ledger.csv.gz')
    store = {}
    for r in q.itertuples():
        keys = [r.period] if not r.period.startswith('gap') else ['gaps']
        if r.period in ('first','second'):
            keys.append('main')
        for key in keys:
            for s in [0,r.side]:
                store.setdefault((key,r.delay,r.clock,s),[]).append(r)
    def rows(r):
        return store.get((r.period,r.delay,r.clock,r.side),[])
    summary = read(DATA/'summary.csv')
    counts = list(summary.columns[summary.columns.get_loc('right'):summary.columns.get_loc('accuracy')])
    assert len(summary)==792 and not summary.duplicated(['period','delay','clock','side','method']).any()
    for r in summary.itertuples():
        allrows = rows(r)
        group = allrows if r.method=='raw' else [x for x in allrows if getattr(x,r.method)]
        assert r.n==len(group)
        assert r.days==DAYS[r.period] and r.silent==r.days-len({(x.t-300000)//DAY for x in group})
        assert r.missed==sum(x.sustained for x in allrows)-r.sustained
        assert r.missed_top==sum(x.sustained and x.top for x in allrows)-sum(x.sustained and x.top for x in group)
        for k in counts:
            assert getattr(r,k)==sum(getattr(x,k) for x in group)
        assert r.priced==r.n-r.missing and r.net_positive==sum(x.net>0 for x in group)
        expect = [np.mean([getattr(x,k) for x in group if not x.missing]) if r.priced else np.nan
                  for k in ('gross','fund','net','stress')]
        expect += [v/r.n if r.n else np.nan for v in [r.right,r.certain,r.possible+r.missing]]
        np.testing.assert_allclose(expect,[r.gross,r.fund,r.net,r.stress,r.accuracy,r.lower,r.upper],atol=1.e-10,rtol=0)
    pairs = read(DATA/'paired.csv')
    for r in pairs.itertuples():
        intervals(rows(r),r)
    splits = read(DATA/'overlap.csv')
    for r in splits.itertuples():
        part = [x for x in rows(r) if x.target]
        other = 'reference' if r.clock=='native' else 'native'
        peer = {x.t:x for x in store[r.period,r.delay,other,0]}
        hits = {t for t,x in peer.items() if x.target}
        def tag(x):
            if x.t not in peer:
                return 'no_setup'
            z = peer[x.t]
            if z.side!=x.side:
                return 'different_side'
            if not z.ready:
                return 'inputs_missing'
            if not z.top:
                return 'below99'
            return 'same' if z.target else 'slot_used'
        if r.group=='far':
            keep = [x for x in part if not any(abs(x.t-t)<=1800000 for t in hits)]
        elif r.group in ('only','conflict'):
            keep = [x for x in part if x.t not in hits] if r.group=='only' else [
                x for x in part if x.t in hits and x.side!=peer[x.t].side]
        else:
            keep = [x for x in part if tag(x)==r.group]
        assert (r.n,r.right,r.fade)==(len(keep),sum(x.right for x in keep),sum(x.fade for x in keep))
    changes = read(DATA/'changes.csv')
    for r in changes.itertuples():
        src = (15,r.clock) if r.change=='15_to_89' else (r.delay,'reference')
        left = {x.t:x for x in store.get((r.period,*src,r.side),[]) if x.target}
        right = [x for x in rows(r) if x.target]
        assert len(right)==len(left)==r.n
        freq = np.zeros((2,2),int)
        for x in right:
            freq[int(left[x.t].right),int(x.right)] += 1
        assert tuple(freq.flatten())==(r.neither,r.gain,r.loss,r.same_right)
    a = dict(summary=len(summary),paired=len(pairs),overlap=len(splits),changes=len(changes))
    print(a)
    pd.DataFrame([a]).to_csv(out/'reports.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
