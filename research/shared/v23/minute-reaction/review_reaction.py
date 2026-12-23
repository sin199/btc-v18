"""Rebuild reported quantities and examine the sign decisions before filtering."""
from audit_reaction import HERE,REV,old,np,pd,sys,Path,pin,read,eq,prior


def totals(r,f,w):
    d = str(r.delay)
    a = f[f.method==r.method]
    b = f[f.method=='direct']
    u = w[w.ready&w['valid'+d]]
    possible = set(u.wave if not r.side else u.wave[u.side==r.side])
    got = set(a.wave[a['early'+d]])
    earlier = set(a.wave[a.early15])
    compare = set(b.wave[b['early'+d]])
    g = a['gross'+d]
    right = g>0
    net = a['net'+d]
    move = a.side*(a.exit-a['price'+d])
    eq([len(a),sum(right),right.mean(),g.isna().sum(),sum(a.touched),sum(a['hit'+d]),sum(a['held'+d]),
        sum(a.complete&(200*move>=a['price'+d])),sum(a.complete&(200*move<=-a['price'+d])),
        sum(a['onset'+d]),len(got),len(possible),len(possible-got),sum(a['joint'+d]),len(compare-got),
        len(got-compare),len(earlier-got),len(got-earlier),g.mean(),a['fund'+d].mean(),net.mean(),
        sum(net>0),a['stress'+d].mean()],
       [r.n,r.right,r.accuracy,r.unknown,r.touched,r.at_price,r.held,r.gain50,r.loss50,r.launch,r.caught,
        r.available,r.missed,r.joint,r.lost_direct,r.new_direct,r.lost_wait,r.new_wait,r.gross,r.fund,r.net,
        r.positive,r.stress])


def subs(r,f):
    q = f[f.method.isin(['react','direct'])]
    present = q.t.duplicated(keep=False)
    new = r.group in ['retained','added']
    both = r.group.startswith('retained')
    a = q[(q.method==('react' if new else 'direct'))&(present==both)]
    if r.side:
        a = a[a.side==r.side]
    eq([len(a),a.right89.sum(),a.wave[a.early89].nunique(),a.net89.mean()],
       [r.n,r.right,r.caught,r.net])
    if r.group=='retained':
        eq(sum(a.side!=a.raw_direct),r.reversed)


def balanced(r,f):
    q = f[f.method.isin(['react','direct'])]
    g = [q.year,(q.day-275)//90,q.side]
    counts = pd.get_dummies(q.method).groupby(g).transform('sum')
    use = q.method==r.method
    a = q[use]
    weights = counts.loc[use].min(axis=1)/counts.loc[use,r.method]
    h = weights[a.right89].sum()
    strata = pd.concat(g,axis=1).loc[weights[weights>0].index].drop_duplicates()
    N = weights.sum()
    eq([len(a),N,len(strata),len(a)-N,h,h/N if N else np.nan,
        (weights*a.net89).sum()/weights[a.complete].sum() if weights[a.complete].sum() else np.nan],
       [r.n,r.kept,r.strata,r.removed,r.expected,r.accuracy,r.net])


def bootstrap(r,f,cal):
    begin = int(cal.begin.min())
    weeks = len(range(begin,int(cal.end.max()),604800000))
    a = f[f.method=='react']
    b = f[f.method=='direct']
    controls = ['raw_direct','away','toward','hour','minute','edge']
    frame = np.zeros((weeks,4+len(controls)))
    for row in a.itertuples():
        outcomes = [row.complete and getattr(row,name)*(row.exit-row.price89)>0 for name in controls]
        frame[(row.t-begin-1)//604800000] += [1,row.right89,0,0,*outcomes]
    for row in b.itertuples():
        frame[(row.t-begin-1)//604800000,2:4] += [1,row.right89]
    rng = np.random.default_rng(2361)
    draws = np.vstack([frame[rng.integers(weeks,size=(250,weeks))].sum(1) for _ in range(40)])
    def limits(z):
        valid = z[np.isfinite(z)]
        return [*np.quantile(valid,[.025,.975]),len(valid)] if len(valid) else [np.nan,np.nan,0]
    with np.errstate(divide='ignore',invalid='ignore'):
        primary = draws[:,1]/draws[:,0]
        eq([len(a),a.right89.sum(),a.right89.mean(),*limits(primary),a.joint89.sum(),a.net89.mean()],
           [r.n,r.right,r.accuracy,r.lo,r.hi,r.draws,r.joint,r.net])
        for i,key in enumerate(['direct']+controls):
            if i==0:
                ok = b.right89
                delta = primary-draws[:,3]/draws[:,2]
            else:
                ok = a.complete&(a[key]*(a.exit-a.price89)>0)
                delta = (draws[:,1]-draws[:,3+i])/draws[:,0]
                eq([sum(~ok&a.right89),sum(ok&~a.right89)],
                   [getattr(r,key+'_fixed'),getattr(r,key+'_spoiled')])
            eq([len(ok),ok.sum(),a.right89.mean()-ok.mean(),*limits(delta)],
               [getattr(r,key+'_'+field) for field in ['n','right','delta','lo','hi','draws']])
    assert r.pass_side==bool(r.side!=0 and r.n>=40 and r.accuracy>=.70 and r.lo>.6 and
                             min(r.direct_lo,r.raw_direct_lo,r.net,r.joint)>0)


def diagnose(calls,f):
    # Descriptive only. No threshold selection and no forecast changes.
    a = f[f.method=='away'].merge(calls[['t','react','raw_react','break_close','overshoot','valid1']],
                                  on='t',how='left',validate='one_to_one')
    a['state'] = np.select([~a.valid1,a.break_close>0,a.overshoot>0],
                           ['invalid','held_beyond','pierced_back'],default='inside')
    for side in [0,1,-1]:
        part = a if side==0 else a[a.side==side]
        for state in ['all','held_beyond','pierced_back','inside','invalid']:
            g = part if state=='all' else part[part.state==state]
            change = g.raw_react!=g.raw_direct
            yield dict(away_side=side,state=state,n=len(g),known=sum(g.complete),away_right=sum(g.right89),
                       toward_right=sum(g.gross89<0),raw_changed=sum(change),raw_away=sum(g.raw_react==g.side),
                       chosen=sum(g.react!=0),away_net=g.net89.mean(),cleared_line=sum(g.touched))


def run(out):
    pin('FORECAST','RESULTS')
    calls = read(HERE/'locked/calls.csv.gz')
    cal = read(REV/'results/calendar.csv')
    ledger = read(HERE/'results/ledger.csv.gz')
    records = {}
    for name,n in [('summary',1152),('matched',24),('changes',48),('paired',12)]:
        records[name] = read(HERE/'results'/(name+'.csv'))
        assert len(records[name])==n
    members = read(old.WAVE/'results/members.csv.gz')
    eligible = []
    for (k,y),w in members[members.year>=2024].groupby(['venue','year']):
        _,m,_,_ = old.data(k,y)
        later = prior.scan(m,w.j.values,3,149)[0]
        eligible.append(w.assign(valid149=(later==w.side)&(w.wave.abs()>=w.t+780000)))
    waves = pd.concat(eligible)
    metrics = []
    checked = dict.fromkeys(records,0)
    for (k,clock),subset in ledger.groupby(['venue','clock']):
        for tag in ['main','2024','2025','2026']:
            def segment(a):
                return a[(a.venue==k)&a.year.isin([2024,2025] if tag=='main' else [int(tag)])]
            f,w,c = segment(subset),segment(waves),segment(cal)
            for name,tab in records.items():
                data = tab[(tab.venue==k)&(tab.clock==clock)&(tab.period==tag)]
                for r in data.itertuples():
                    sample = f[f.side==r.side] if r.side else f
                    if name=='summary':
                        totals(r,sample,w)
                    elif name=='matched':
                        balanced(r,sample)
                    elif name=='changes':
                        subs(r,f)
                    else:
                        bootstrap(r,sample,c)
                    checked[name] += 1
            metrics.extend(dict(venue=k,clock=clock,period=tag,**a) for a in
                           diagnose(segment(calls[calls.clock==clock]),f))
    assert checked=={k:len(t) for k,t in records.items()}
    print('verified',checked,flush=True)
    pd.DataFrame(metrics).to_csv(out,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
