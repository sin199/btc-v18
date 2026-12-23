"""Recheck the summaries by row, individual weighting, pair enumeration and direct week draws."""
from audit_mix import HERE,old,pd,np,read,eq,check,sys,Path
from lock_mix import REV


def week_draws(q,calendar,cols):
    low = int(calendar.begin.min())
    weeks = len(range(low,int(calendar.end.max()),604800000))
    mat = np.zeros((weeks,1+len(cols)))
    for row in q.itertuples():
        mat[(row.t-low-1)//604800000] += [1]+[getattr(row,c) for c in cols]
    rng = np.random.default_rng(2370)
    sims = np.vstack([mat[rng.integers(weeks,size=(250,weeks))].sum(1) for _ in range(40)])
    use = sims[:,0]>0
    return int(sum(mat[:,0]>0)),sims[use,1:]/sims[use,:1]


def compare(q,c,r):
    cols = ['correct89','fade89','trend89','plain89']
    active,draws = week_draws(q,c,cols)
    eq([active,len(draws),len(q),sum(q.correct89),q.correct89.mean(),*np.quantile(draws[:,0],[.025,.975]),
        q.net89.mean(),sum(q.joint89)],[r.weeks,r.draws,r.n,r.right,r.accuracy,r.lo,r.hi,r.net,r.joint])
    for i,key in enumerate(['fade','trend','plain'],1):
        delta = q.correct89.astype(int)-q[key+'89'].astype(int)
        eq([q[key+'89'].sum(),sum(delta==1),sum(delta==-1),delta.mean(),
            *np.quantile(draws[:,0]-draws[:,i],[.025,.975])],
           [getattr(r,key+'_'+tag) for tag in ('right','gain','lost','delta','low','high')])
    assert r.passed==(r.n>=40 and r.accuracy>=.7 and min(r.fade_low,r.plain_low,r.net,r.joint)>0 and r.lo>.6)


def weighting(f,r):
    keys = ['away','guard','direct','mix']
    valid = f[f.method.isin(keys)].copy()
    valid['block'] = (valid.day-275)//90
    counts = valid.groupby(['year','block','side','method']).size().unstack(fill_value=0)
    a = valid[valid.method==r.method].set_index(['year','block','side'])
    weights = (counts.min(axis=1)/counts[r.method]).reindex(a.index).to_numpy()
    def weighted(col):
        return weights@a[col].fillna(0).to_numpy()
    total = weights.sum()
    eq([len(a),total,len(a)-total,sum((counts>0).all(1)),weighted('correct89'),weighted('correct89')/total,
        weighted('gain89'),weighted('loss89'),weighted('net89')/weighted('complete')],
       [r.n,r.kept,r.lost,r.strata,r.expected_right,r.accuracy,r.expected_gain,r.expected_loss,r.net])


def summary(f,w,r):
    d = str(r.delay)
    q = f[f.method==r.method]
    waves = w[w.ready&w['valid'+d]]
    all_ids = set(waves.wave if not r.side else waves.wave[waves.side==r.side])
    caught = set(q.wave[q['early'+d]])
    ref = set(f.wave[f.method.eq('away')&f['early'+d]])
    gross = q['gross'+d]
    right = gross>0
    launched = q['launch'+d]
    held = right&(q['mid30'+d]>0)&(q['mid45'+d]>0)
    assert caught<=all_ids
    net = q['net'+d]
    eq([len(q),right.sum(),right.mean(),gross.isna().sum(),sum(q['gain'+d]),sum(q['loss'+d]),
        launched.sum(),sum(launched&right),sum(~launched&right),held.sum(),sum(held&q['early'+d]&(gross>14)),
        len(caught),len(all_ids),len(all_ids-caught),len(ref-caught),len(caught-ref),
        gross.mean(),q['funding'+d].mean(),net.mean(),q['stress'+d].mean(),sum(net>0)],
       [r.n,r.right,r.accuracy,r.unknown,r.gain50,r.loss50,r.onsets,r.onset_right,r.rest_right,
        r.held,r.joint,r.caught,r.available,r.missed,r.lost,r.new,r.gross,r.fund,r.net,r.stress,r.positive])


def ranking(f,r):
    a = f[(f.method==r.method)&f.complete]
    val,label = (a.p_launch,a.launch89) if r.target=='launch' else (a.score_mix,a.correct89)
    diff = val[label].values[:,None]-val[~label].values
    auc = ((diff>0)+.5*(diff==0)).mean() if diff.size else np.nan
    eq([len(a),sum(label),val.mean(),label.mean(),auc],[r.n,r.positive,r.mean_score,r.frequency,r.auc])


if __name__=='__main__':
    check('FORECAST','RESULTS')
    ledger = read(HERE/'results/ledger.csv.gz')
    members = read(old.WAVE/'results/members.csv.gz')
    calendar = read(REV/'results/calendar.csv')
    for name,count in [('summary',288),('paired',6),('matched',24),('ranking',24)]:
        table = read(HERE/'results'/(name+'.csv'))
        assert len(table)==count
        for (k,p),frame in table.groupby(['venue','period']):
            def group(a):
                years = [2024,2025] if p=='main' else [int(p)]
                return a[(a.venue==k)&a.year.isin(years)]
            f,w,c = map(group,[ledger,members,calendar])
            for r in frame.itertuples():
                a = f if not getattr(r,'side',0) else f[f.side==r.side]
                if name=='summary':
                    summary(a,w,r)
                elif name=='paired':
                    compare(a[a.method=='mix'],c,r)
                elif name=='matched':
                    weighting(a,r)
                else:
                    ranking(f,r)
        print(name,count,'verified')
