"""Predeclared secondary analysis. Never feed outcomes or match results to decisions."""
from grid import D,np,pd,PERIODS
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching


def upper_bound(times,events,early):
    # Oracle may pick either side at the original timestamps. Unique pairs only.
    col = {i:j for j,i in enumerate(times)}
    edges = [(r,col[i]) for r,(_,_,f,slots) in enumerate(events)
             for i in slots if i in col and (not early or (f-i)*300>=615)]
    if not edges:
        return 0
    row,ids = zip(*edges)
    matrix = csr_matrix((np.ones(len(row)),(row,ids)),shape=(len(events),len(col)))
    return int(np.sum(maximum_bipartite_matching(matrix,perm_type='column')>=0))


def context(k,period,name,g,d,a,ev,events):
    start,stop = PERIODS[period]
    above = g[(g.side!=0)&(g.score>=g.cut)]
    daily = np.bincount((np.array(list(d),int)-start)//D,minlength=(stop-start)//D)
    return dict(venue=k,period=period,policy=name,grid=len(g),maximum=g.score.max(),
                cut_min=g.cut.min(),cut_max=g.cut.max(),raw=len(above),sent=len(d),
                active_days=sum(daily>0),peak=daily.max(),events=len(events),hits=ev.i.count(),
                either_side_bound=upper_bound(d,events,False),early=ev.early.sum(),
                early_bound=upper_bound(d,events,True))


def compare_times(k,period,old,new):
    a,e = old
    x,y = new
    assert e.e.equals(y.e)
    start,stop = PERIODS[period]
    n = (stop-start)//D
    rng = np.random.default_rng(190910)
    ids = rng.integers(n,size=(10000,(n+6)//7,1))
    draws = ((ids+np.arange(7))%n).reshape(10000,-1)[:,:n]
    def counts(ix):
        return np.bincount((np.array(ix,int)-start)//D,minlength=n)[draws].sum(1)
    def early_f1(u,v):
        total = counts(u.i if len(u) else [])+counts(v.e)
        top = 2*counts(v.loc[v.early,'e'])
        return np.divide(top,total,out=np.full(len(total),np.nan),where=total>0)
    def score(u,v):
        return 2*v.early.sum()/(len(u)+len(v))
    delta = early_f1(x,y)-early_f1(a,e)
    low,high = np.nanquantile(delta,[.0125,.9875])
    z = dict(venue=k,period=period,old_n=len(a),new_n=len(x),old_f1=score(a,e),
             new_f1=score(x,y),delta=score(x,y)-score(a,e),lo=low,hi=high,valid=np.isfinite(delta).sum())
    for label,u,v in (('hit',e.i.notna(),y.i.notna()),('early',e.early,y.early)):
        z[label+'_gain'] = sum(v&~u)
        z[label+'_loss'] = sum(u&~v)
    return z


def changes(k,period,name,old,new):
    a,e = old
    x,y = new
    def key(t):
        return {(r.i,r.side):r.net_bp for r in t.itertuples()}
    o,c = key(a),key(x)
    removed,added = o.keys()-c.keys(),c.keys()-o.keys()
    assert e.e.equals(y.e)
    return dict(venue=k,period=period,comparison=name,kept=len(o.keys()&c.keys()),
                removed=len(removed),added=len(added),reversed=sum((i,-s) in c for i,s in removed),
                removed_bp=np.mean([o[q] for q in sorted(removed)]) if removed else np.nan,
                added_bp=np.mean([c[q] for q in sorted(added)]) if added else np.nan,
                gains=sum(e.i.isna()&y.i.notna()),losses=sum(y.i.isna()&e.i.notna()),
                early_gains=sum(y.early&~e.early),early_losses=sum(e.early&~y.early))


def controls(k,period,a,x):
    # Same-size uniform retention of original calls, keeping their original sides.
    assert len(a)>0
    ids = set(x.i) if len(x) else set()
    old = a.loc[a.i.isin(ids)]
    assert len(old)==len(x)
    profit = x.net_bp.sum() if len(x) else 0
    return dict(venue=k,period=period,sent=len(x),original=len(a),cash=0,
                kept_sides_bp=old.net_bp.sum()/len(a),observed_bp=profit/len(a),
                uniform_bp=a.net_bp.mean()*len(x)/len(a),
                best_bp=x.net_bp.max() if len(x) else np.nan,
                without_best_bp=(profit-x.net_bp.max())/(len(x)-1) if len(x)>1 else np.nan)


def group_calls(k,period,name,a):
    for key,x in a.groupby('reason'):
        yield dict(venue=k,period=period,policy=name,reason=key,sent=len(x),
                   correct=x.correct.sum(),positive=x.positive.sum(),gross_bp=x.gross.mean(),
                   net_bp=x.net_bp.mean(),per_alert_contribution=x.net_bp.sum()/len(a))
