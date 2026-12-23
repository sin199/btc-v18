"""Independent aggregates with timestamp joins, direct block draws and exhaustive AUC pairs."""
from audit_paths import HERE,old,pd,np,read,eq,check,json
from lock_paths import REV


def totals(a,f,w):
    d = str(a.delay)
    sent = f if not a.side else f[f.side==a.side]
    q = sent[sent.method==a.method]
    baseline = sent[sent.method=='away']
    ref = set(baseline.wave[baseline['early'+d]])
    got = set(q.wave[q['early'+d]])
    ok = w[w.ready&w['valid'+d]]
    all_keys = set(ok.wave if not a.side else ok.wave[ok.side==a.side])
    gross = q['gross'+d]
    right = gross>0
    hit = q['touched'+d]
    held = right&(q['mid30'+d]>0)&(q['mid45'+d]>0)
    net = q['net'+d]
    assert got<=all_keys
    eq([len(q),right.sum(),right.mean(),gross.isna().sum(),sum(hit),sum(~hit&right),
        gross.mean(),q['funding'+d].mean(),net.mean(),sum(net>0),q['stress'+d].mean(),held.sum(),
        sum(q['early'+d]&held&(gross>14)),len(got),len(all_keys),len(all_keys-got),len(got-ref),len(ref-got)],
       [a.n,a.right,a.accuracy,a.unknown,a.touched,a.clear_right,a.gross,a.fund,a.net,a.positive,
        a.stress,a.held,a.joint,a.caught,a.possible,a.missed,a.new,a.lost])


def state_report(a,f,h):
    q = f[f.complete]
    if a.u:
        q = q[q.u==a.u]
    i = a.state
    p = q['p'+str(i)]
    event = q.state89==i
    dif = p[event].values[:,None]-p[~event].values
    area = (np.count_nonzero(dif>0)+0.5*np.count_nonzero(dif==0))/dif.size if dif.size else np.nan
    base = q.u.map({u:h[f'{a.venue}_{u}']['freq'][str(i)] for u in [1,-1]})
    def brier(a):
        return np.where(event,(1-a)**2,a**2).mean() if len(a) else np.nan
    forward = q.path==q.u
    eq([len(q),sum(event),event.mean(),p.mean(),brier(p),brier(base),brier(base)-brier(p),area,
        sum(event&forward),sum(forward),sum(event&q.touched89),sum(event&q.correct89),sum(event&q.early89)],
       [a.priced,a.count,a.frequency,a.predicted,a.brier,a.prior_brier,a.improvement,a.auc,
        a.reported_toward,a.toward_total,a.touched,a.correct,a.early])


def contrast(a,f,cal):
    start = int(cal.begin.min())
    n = len(range(start,int(cal.end.max()),604800000))
    q = f.pivot(index='t',columns='method',values='correct89')
    directions = f.pivot(index='t',columns='method',values='side')
    if a.side:
        q = q[directions.path==a.side]
    refs = ['away','binary','toward','shape']
    x = np.zeros((n,6))
    for r in q.itertuples():
        x[(r.Index-1-start)//604800000] += [1,r.path,*[getattr(r,b) for b in refs]]
    rng = np.random.default_rng(2362)
    obs = np.vstack([x[rng.integers(n,size=(250,n))].sum(1) for _ in range(40)])
    obs = obs[obs[:,0]>0]
    def limits(v):
        return np.quantile(v,[.025,.975])
    rate = obs[:,1:]/obs[:,:1]
    subset = f[(f.method=='path')&f.t.isin(q.index)]
    eq([len(q),q.path.sum(),q.path.mean(),*limits(rate[:,0]),len(obs),sum(x[:,0]>0),
        subset.net89.mean(),subset.joint89.sum()],
       [a.n,a.right,a.accuracy,a.lo,a.hi,a.draws,a.weeks,a.net,a.joint])
    for i,key in enumerate(refs,1):
        diff = q.path.astype(int)-q[key].astype(int)
        b = directions.loc[q.index]
        eq([sum(b.path!=b[key]),q[key].sum(),sum(diff==1),sum(diff==-1),diff.mean(),*limits(rate[:,0]-rate[:,i])],
           [getattr(a,key+'_'+v) for v in ['flips','right','fixed','spoiled','delta','lo','hi']])
    assert a.target==bool(a.side!=0 and a.n>=40 and a.accuracy>=.70 and a.lo>.60 and a.net>0 and a.joint>0)


def overlaps(a,q):
    if a.sample!='all':
        q = q[q.same==(a.sample=='same')]
    b = q.complete&(q.away*(q.exit-q.entry89)>0)
    r = q.correct89
    eq([len(q),sum(r),r.mean(),sum(b),b.mean(),sum(q.side!=q.away),sum(~b&r),sum(b&~r),sum(~q.complete),q.net89.mean()],
       [a.n,a.right,a.accuracy,a.away_right,a.away_accuracy,a.changed,a.fixed,a.spoiled,a.unknown,a.net])


def verify():
    check('FORECAST','RESULTS')
    f = read(HERE/'results/ledger.csv.gz')
    w = read(old.WAVE/'results/members.csv.gz')
    cal = read(REV/'results/calendar.csv')
    q = read(HERE/'locked/calls.csv.gz')
    h = json.loads((HERE/'locked/models.json').read_text())
    path = f[f.method=='path'].copy().reset_index(drop=True)
    eq(path.t,q.t)
    for p in ['p-3','p-2','p-1','p0','p1','p2']:
        path[p] = q[p]
    changes = path[path.path!=path.away].reset_index(drop=True)
    flips = read(HERE/'results/flips.csv')
    pd.testing.assert_frame_equal(changes,flips[changes.columns])
    eq(flips.fixed,changes.correct89)
    eq(flips.spoiled,changes.complete&(changes.away*(changes.exit-changes.entry89)>0))
    for tag,count in [('summary',480),('overlap',48),('states',288),('paired',12)]:
        data = read(HERE/'results'/(tag+'.csv'))
        assert len(data)==count
        for (k,clock,period),table in data.groupby(['venue','clock','period']):
            def subset(d):
                return d[(d.venue==k)&d.year.isin([2024,2025] if period=='main' else [int(period)])]
            segment = subset(f[f.clock==clock])
            chosen = subset(path[path.clock==clock])
            if tag=='summary':
                waves = subset(w)
            for a in table.itertuples():
                if tag=='summary':
                    totals(a,segment,waves)
                elif tag=='states':
                    state_report(a,chosen,h)
                elif tag=='paired':
                    contrast(a,segment,subset(cal))
                else:
                    overlaps(a,chosen)
        print(tag,len(data),'verified',flush=True)
    print('flips',len(flips),'verified')


if __name__=='__main__':
    verify()
