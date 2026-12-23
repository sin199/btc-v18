"""Only read locked decisions. Use each venue's own reference and settlement prices."""
from decide import HERE, REV, old, read, check, np, pd, H, D, CASES, STEP, GZIP, Path, sys, LINES
from score_reversal import book, WEEK

GROUPS = {'late':[2024,2025], 'earlier':[2022,2023], 'four':[2022,2023,2024,2025],
          'old':[2020,2021], **{str(y):[y] for y in range(2020,2027)}}
BASES = ['toward','away','hour']


def evaluate(k,y,q,w):
    b,m,v,_ = old.data(k,y)
    assert len(q) and q.state.eq('sent').all()
    # Supply the common settlement function with a single sent mask, retaining both sets.
    f = book(k,y,b,m,v,q.assign(combined='sent',hour='none',joint='none',expiry='none'),w)
    f = f.drop(columns=['combined','joint','expiry'])
    f['hour'] = q.hour.values
    j,u,side,level = [f[name].to_numpy() for name in ['j','u','side','level2']]
    start = (j+1)*5
    f['signal'] = np.rint(b.close.values[j]*10000).astype('int64')
    f['exit'] = m[start+59,3].astype('int64')
    for d,lag in [('89',2),('15',1)]:
        entry = m[start+lag,0].astype('int64')
        window = start[:,None]+np.arange(lag)
        hi,lo = m[window,1].max(1).astype('int64'),m[window,2].min(1).astype('int64')
        near = np.where(u>0,hi,lo)
        f['entry'+d] = entry
        f['untouched'+d] = v[j]&(u*(level-2*near)>0)
        f['clear'+d] = f['untouched'+d]&(u*(level-2*entry)>0)
        for name,direction in zip(BASES,[u,-u,f.hour.values],strict=True):
            f[name+d] = v[j]&(direction*(f.exit-entry)>0)
        assert (f['correct'+d]==(v[j]&(side*(f.exit-entry)>0))).all()
    return f


def stats(f,w):
    for d in ('89','15'):
        eligible = w[w.ready & w['valid'+d]]
        for side in (0,1,-1):
            denominator = set(eligible.wave if not side else eligible.wave[eligible.side==side])
            for name in LINES:
                group = f[f.line==name]
                if side:
                    group = group[group.side==side]
                for kind in ['all','follow','reject']:
                    a = group if kind=='all' else group[group.reason==kind]
                    got = set(a.wave[a['early'+d]])
                    assert got<=denominator
                    net = a['net'+d]
                    correct = a['correct'+d]
                    yield dict(line=name,delay=int(d),side=side,kind=kind,sent=len(a),priced=int(a.complete.sum()),
                               right=int(correct.sum()),wrong=int((~correct).sum()),accuracy=correct.mean(),
                               **{key:int(a[key+d].sum()) for key in BASES},
                               touched=int(sum(a.complete&~a['untouched'+d])),
                               clear_right=int(sum(correct&a['clear'+d])),held=int(a['held'+d].sum()),
                               caught=len(got),available=len(denominator),missed=len(denominator-got),
                               joint=int(a['joint'+d].sum()),positive=int(sum(net>0)),
                               gross=a['gross'+d].mean(),fund=a['funding'+d].mean(),
                               net=net.mean(),stress=a['stress'+d].mean())


def paired(f,begin,end):
    n = (end-begin+WEEK-1)//WEEK
    indices = np.random.default_rng(2301).integers(n,size=(10000,n))
    multiplicity = np.array([np.bincount(row,minlength=n) for row in indices])
    for side in [0,1,-1]:
        a = f[f.line=='prior']
        if side:
            a = a[a.side==side]
        ix = (a.t.values-1-begin)//WEEK
        obs = np.zeros((n,5))
        np.add.at(obs,ix,np.column_stack([np.ones(len(a)),a.correct89,*[a[k+'89'] for k in BASES]]))
        boot = multiplicity@obs
        boot = boot[boot[:,0]>0]
        rates = boot[:,1:]/boot[:,0,None]
        def limits(values):
            return np.percentile(values,[2.5,97.5]) if len(values) else [np.nan,np.nan]
        lo,hi = limits(rates[:,0])
        report = dict(side=side,sent=len(a),accuracy=a.correct89.mean(),weeks=int(sum(obs[:,0]>0)),
                      low=lo,high=hi,draws=len(boot),joint=int(a.joint89.sum()),net=a.net89.mean())
        for i,name in enumerate(BASES,1):
            v = a[name+'89'].mean()
            left,right = limits(rates[:,0]-rates[:,i])
            report.update({name:v,name+'_delta':a.correct89.mean()-v,name+'_low':left,name+'_high':right})
        report['pass_gate'] = bool(len(a)>=40 and report['accuracy']>=.70 and lo>.6 and
                  all(report[k+'_low']>0 for k in BASES) and report['net']>0 and report['joint']>0)
        yield report


def matched(f):
    g = f.assign(block=(f.day-275)//90,session=(f.j%D)//96)
    keys = ['year','block','side','session','near','line']
    a = g.groupby(keys).correct89.agg(['size','sum']).unstack(fill_value=0)
    for side in [0,1,-1]:
        q = a if not side else a[a.index.get_level_values('side')==side]
        n = q['size'].min(axis=1)
        for line in LINES:
            size = q['size'][line]
            hits = (q['sum'][line]/size*n).sum()
            yield dict(line=line,side=side,count=int(size.sum()),common=int(n.sum()),discard=int(size.sum()-n.sum()),
                       strata=int(sum(n>0)),expected=hits,accuracy=hits/n.sum() if n.sum() else np.nan)


def run(out):
    check('DECISIONS')
    w = pd.concat([read(old.WAVE/'results/members.csv.gz'),read(REV/'results/early_windows.csv.gz')],ignore_index=True)
    cal = read(REV/'results/calendar.csv')
    calls = read(HERE/'locked/alerts.csv.gz')
    parts = []
    for k,y in CASES:
        q = calls[(calls.venue==k)&(calls.year==y)]
        members = w[(w.venue==k)&(w.year==y)]
        parts.append(evaluate(k,y,q,members))
        print(k,y,len(q),flush=True)
    ledger = pd.concat(parts,ignore_index=True)
    tables = {s:[] for s in ['summary','paired','matched']}
    for k in ['bn','okx']:
        for tag,years in GROUPS.items():
            def choose(df):
                return df[(df.venue==k)&df.year.isin(years)]
            info = choose(cal)
            if info.empty:
                continue
            f = choose(ledger)
            def add(name,values):
                tables[name].extend(dict(venue=k,period=tag,**row) for row in values)
            add('summary',stats(f,choose(w)))
            if tag in ('late','four','earlier','old','2026'):
                add('paired',paired(f,info.begin.min(),info.end.max()))
                add('matched',matched(f))
    out.mkdir(exist_ok=False)
    ledger.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    for name,batch in tables.items():
        pd.DataFrame(batch).to_csv(out/(name+'.csv'),index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
