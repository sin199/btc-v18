"""Reprice target signals at fixed arrival offsets using verified public aggregate trades."""
from clock_usdc import HERE,read,check,np,pd,sys,Path,MIN,BEGIN,PERIODS


def grade():
    q = read(HERE/'graded/ledger.csv.gz')
    a = q[q.target&q.clock.isin(['native','mirror'])].copy()
    raw = read(HERE/'prints/prints.csv').set_index('due')
    assert raw.index.is_unique and (raw.before_ms<raw.index).all() and (raw.ms>=raw.index).all()
    assert (raw.before_id<raw.id).all()
    m = np.load(HERE/'data/bars.npz')['one']
    due = a.t+a.delay*1000
    ok = ~a.missing
    for k,t in [('entry',due),('exit',due+15*MIN)]:
        when = t.map(raw.ms)
        px = t.map(raw.px)
        timely = ((when-t)<=5000)&(when//MIN==t//MIN)
        in_range = (a[k+'_lo']<=px)&(px<=a[k+'_hi'])
        ok = ok&timely&in_range
        a[k+'_wait'] = when-t
        a[k+'_px'] = px
        a[k+'_outside'] = timely&~in_range
    a['unpriced'] = ~ok
    d = a.exit_px-a.entry_px
    a['print_hit'] = ok&(d*a.side>0)
    a['print_flat'] = ok&(d==0)
    at = (a.t.values-BEGIN)//MIN
    a['print_fade'] = ok&~a.bad_prior5&(np.where(m[at-5,0]>m[at-1,3],1,-1)*d>0)
    a['lost'] = a.right&~a.print_hit
    a['gained'] = ~a.right&a.print_hit
    assert not ((a.certain&~a.print_hit&ok)|(~a.possible&a.print_hit)).any()
    return a


def run(out):
    check('DATA','LOCK','GRADE','RESULTS','PRINTS')
    a = grade()
    cols = ('period clock t delay side right print_hit print_flat print_fade '
            'unpriced entry_px exit_px entry_wait exit_wait entry_outside exit_outside lost gained').split()
    out.mkdir(exist_ok=False)
    a[cols].sort_values(['t','delay','clock']).to_csv(out/'events.csv',index=False)
    rows = []
    for k,parts in PERIODS.items():
        for clock in ('native','mirror'):
            for delay in (15,89):
                scope = a[(a.clock==clock)&(a.delay==delay)&a.period.isin(parts)]
                for side in (0,1,-1):
                    f = scope[scope.side==side] if side else scope
                    measures = {key:int(f[key].sum()) for key in
                                'right print_hit print_flat print_fade unpriced lost gained'.split()}
                    rows.append(dict(period=k,clock=clock,side=side,delay=delay,n=len(f),**measures,
                                     rate=f.print_hit.mean(),median_wait_ms=f.entry_wait.median(),
                                     max_wait_ms=f.entry_wait.max()))
    summary = pd.DataFrame(rows)
    summary.to_csv(out/'summary.csv',index=False)
    print(summary.query("period in ['main','recent'] & (side==0 | (delay==89 & period=='main'))").round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
