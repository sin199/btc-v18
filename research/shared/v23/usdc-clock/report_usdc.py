"""Frozen comparison plus a descriptive clock disagreement decomposition."""
from clock_usdc import HERE,check,read,MIN,DAY,PERIODS,WINDOWS,np,pd,sys,Path

COUNTS = ('right flat missing hit5 hit30 sustained certain opposite ambiguous possible '
          'first_right first_wrong dual quiet fade trend5 trend60 long short '
          'bad_prior5 bad_prior60 fund_event').split()
METHODS = ['target','later','first99','top','first95','raw']
START = WINDOWS['first'][0]
WEEK = DAY*7
N = (WINDOWS['gap26'][0]-START+WEEK-1)//WEEK


def stats(f):
    n = len(f)
    d = dict(n=n,**{k:int(f[k].sum()) for k in COUNTS})
    d.update(accuracy=d['right']/n if n else np.nan,
             lower=d['certain']/n if n else np.nan,
             upper=(d['possible']+d['missing'])/n if n else np.nan,
             priced=n-d['missing'],net_positive=int((f.net>0).sum()),
             **{k:f[k].mean() for k in ['gross','fund','net','stress']})
    return d


def paired(q,draws):
    ix = (q.t.values-1-START)//WEEK
    assert ((0<=ix)&(ix<N)).all()
    def sample(flag):
        return np.bincount(ix,weights=flag.astype(float),minlength=N)
    counts = np.stack([sample(flag) for flag in (q.target,q.right&q.target,q.fade&q.target,
                                                 q.later,q.right&q.later)],axis=1)
    def metrics(x):
        n,correct,fade,m,later = x.T
        with np.errstate(invalid='ignore',divide='ignore'):
            return dict(acc=correct/n,vs_fade=(correct-fade)/n,vs_later=correct/n-later/m)
    d = metrics(counts.sum(0))
    for key,z in metrics(draws@counts).items():
        finite = z[np.isfinite(z)]
        d[key+'_draws'] = len(finite)
        d[key+'_low'],d[key+'_high'] = np.quantile(finite,[.025,.975]) if len(finite) else (np.nan,np.nan)
    return d


def compare(q,by_clock,tag,side):
    other = by_clock[{'mirror':'native','reference':'native','native':'reference','stale':'native'}[tag]]
    selected = q[q.target]
    peer = other[other.target]
    match = selected.t.isin(peer.t)
    same = match&selected.side.eq(selected.t.map(peer.set_index('t').side))
    # Excluding nearby alerts is retrospective and cannot be applied in real time.
    ts = np.sort(peer.t.values)
    far = ts.searchsorted(selected.t+30*MIN,'right')==ts.searchsorted(selected.t-30*MIN)
    assert (far<=~match).all()
    for name,keep in [('same',same),('conflict',match&~same),('only',~match),('far',far)]:
        yield dict(group=name,**stats(selected[keep]))
    # Diagnostic only: first observed reason the other market did not select it.
    aligned = other.set_index('t').reindex(selected.t)
    code = np.select([aligned.side.isna(),aligned.side.to_numpy()!=selected.side.to_numpy(),
                      aligned.ready.eq(False),aligned.top.eq(False),aligned.first95.eq(False)],
                     ['no_setup','different_side','inputs_missing','below99','slot_used'],'same')
    assert np.array_equal(code=='same',same)
    for name in ['no_setup','different_side','inputs_missing','below99','slot_used']:
        yield dict(group=name,**stats(selected[code==name]))


def changes(before,after):
    assert (before.t.values==after.t.values).all() and (before.side.values==after.side.values).all()
    x,y = before.right.values,after.right.values
    return dict(n=len(x),same_right=(x&y).sum(),gain=(~x&y).sum(),loss=(x&~y).sum(),
                neither=(~x&~y).sum(),incomplete=(before.missing.values|after.missing.values).sum())


def run(out):
    check('DATA','LOCK','GRADE')
    a = read(HERE/'graded/ledger.csv.gz')
    draws = np.stack([np.bincount(x,minlength=N) for x in
                      np.random.default_rng(2380).integers(N,size=(10000,N))])
    summary,pairs,split,swaps = [],[],[],[]
    for period,parts in PERIODS.items():
        scope = a[a.period.isin(parts)]
        days = sum(WINDOWS[k][1] for k in parts)
        for delay,f in scope.groupby('delay'):
            by_clock = dict(list(f.groupby('clock')))
            for clock,allrows in by_clock.items():
                for side in [0,-1,1]:
                    key = dict(period=period,delay=delay,clock=clock,side=side)
                    q = allrows[allrows.side==side] if side else allrows
                    total,top = q.sustained.sum(),(q.top&q.sustained).sum()
                    for method in METHODS:
                        g = q if method=='raw' else q[q[method]]
                        summary.append(dict(**key,method=method,days=days,
                                            silent=days-((g.t-1)//DAY).nunique(),
                                            missed=total-g.sustained.sum(),
                                            missed_top=top-(g.sustained&g.top).sum(),**stats(g)))
                    if period=='main':
                        pairs.append(dict(**key,**paired(q,draws)))
                    if len(by_clock)==4:
                        split.extend(dict(**key,**r) for r in compare(q,by_clock,clock,side))
                    b = q[q.target].sort_values('t')
                    if delay==89:
                        other = scope[(scope.delay==15)&(scope.clock==clock)&scope.t.isin(b.t)].sort_values('t')
                        swaps.append(dict(**key,change='15_to_89',**changes(other,b)))
                    if clock=='mirror':
                        other = by_clock['reference']
                        other = other[other.t.isin(b.t)].sort_values('t')
                        swaps.append(dict(**key,change='reference_to_mirror',**changes(other,b)))
    out.mkdir(exist_ok=False)
    for name,rows in [('summary',summary),('paired',pairs),('overlap',split),('changes',swaps)]:
        pd.DataFrame(rows).to_csv(out/(name+'.csv'),index=False)
    g = a[a.target].copy()
    g['close_utc'] = pd.to_datetime(g.t,unit='ms',utc=True)
    for col in ['p','end','entry_hi','entry_lo','exit_hi','exit_lo']:
        g[col] = g[col]/10000
    g.sort_values(['t','delay','clock']).to_csv(out/'events.csv',index=False)
    p = pd.DataFrame(pairs).query("delay==89 & clock=='native'").set_index('side')
    s = pd.DataFrame(summary).query("period=='main' & delay==89 & clock=='native' & method=='target'").set_index('side')
    criteria = []
    for side in [-1,1]:
        criteria.extend([(side,'n>=40',s.loc[side,'n'],s.loc[side,'n']>=40),
                         (side,'accuracy>=0.70',p.loc[side,'acc'],p.loc[side,'acc']>=.70),
                         (side,'low>0.60',p.loc[side,'acc_low'],p.loc[side,'acc_low']>.60)])
    for k in ['vs_fade_low','vs_later_low']:
        criteria.append((0,k+'>0',p.loc[0,k],p.loc[0,k]>0))
    verdict = pd.DataFrame(criteria,columns=['side','rule','value','passed'])
    verdict.to_csv(out/'checks.csv',index=False)
    print(verdict.to_string(index=False))
    print('supported',verdict.passed.all())


if __name__=='__main__':
    run(Path(sys.argv[1]))
