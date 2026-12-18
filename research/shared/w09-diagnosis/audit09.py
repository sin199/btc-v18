"""Evaluation-only one-to-one events, error taxonomies and cash-flow accounting."""
from collections import defaultdict
from grid import np,pd,utc,D

SIDES = (0,1,-1)
COSTS = [(0,0),(2,0),(5,2),(10,0),(10,5)]


def net(x,y,side,fee=5,slip=2):
    a = x*(1+side*slip/1e4)
    b = y*(1-side*slip/1e4)
    return (side*1e4*(b-a)-fee*(a+b))/x


def universe(b,lo,hi):
    c = b[:,4]
    events = []
    for s in (1,-1):
        shocks = np.flatnonzero(s*(c[12:hi]/c[:hi-12]-1)>=.01-1e-12)+12
        for e in shocks[np.diff(shocks,prepend=-100)>12]:
            if e<lo+12:
                continue
            first = next(i for i in range(e-11,e+1) if s*(c[i]/c[e-12]-1)>=.0025-1e-12)
            slots = [i for i in range(e-12,min(first,e-1,hi-12))
                     if s*(c[e]/c[i]-1)>=.0075-1e-12 and s*(c[e]/b[i+2,1]-1)>=.005-1e-12]
            events.append((e,s,first,slots))
    return sorted(events)


def reason(slots,ready,raw,sent,s,hit,anchor):
    crosses = [i for i in slots if i in raw]
    same = [i for i in crosses if raw[i]==s]
    if hit:
        return 'hit'
    if not slots:
        return 'no_window'
    if not any(i in ready for i in slots):
        return 'missing'
    if not crosses:
        return 'below_or_tie'
    if any(sent.get(i)==s for i in slots):
        return 'used'
    if not same:
        return 'opposite_only'
    if not any(i in anchor for i in same):
        return 'cooldown'
    return 'filtered'


def classify(i,s,pool,b):
    # Ascertain whether changing the side alone could reach an eligible event.
    if any(i in slots and side==s for e,side,f,slots in pool):
        return 'duplicate'
    if any(i in slots for e,side,f,slots in pool):
        return 'opposite_window'
    if not pool:
        return 'no_event'
    prior = [(e,d) for e,d,f,_ in pool if i<f]
    if not prior:
        return 'after_start'
    if not any(d*(b[e,4]/b[i,4]-1)>=.0075-1e-12 for e,d in prior):
        return 'insufficient_move'
    return 'lost_on_delay'


def match(b,events,grid,sent,prefix='',anchor=None):
    ready = set(grid.index)
    above = grid[(grid[prefix+'score']>=grid[prefix+'cut'])&(grid[prefix+'side']!=0)]
    raw = above[prefix+'side'].to_dict()
    if anchor is None:
        anchor = sent
    assert set(sent)<=set(anchor)<=set(raw) and all(np.diff(list(anchor))>=7)
    near = defaultdict(list)
    hits,rows = {},[]
    for e,s,first,slots in events:
        i = next((j for j in slots if sent.get(j)==s and j not in hits),None)
        is_early = i is not None and (first-i)*300-15>=600
        early = [j for j in slots if (first-j)*300>=615]
        if i is not None:
            hits[i] = e,is_early
        for j in range(e-12,e-1):
            near[j].append((e,s,first,slots))
        row = dict(e=e,utc=utc(e),seg=int(grid.seg.iloc[0]+30*((e//D-grid.seg.iloc[0])//30)),
                   side=s,first=first,i=i,early=is_early,slots=len(slots),early_slots=len(early),
                   valid=sum(j in ready for j in slots),above=sum(j in raw for j in slots),
                   same=sum(raw.get(j)==s for j in slots),any_call=sum(j in sent for j in slots))
        for name,choices,hit in [('reason',slots,i is not None),('early_reason',early,is_early)]:
            row[name] = reason(choices,ready,raw,sent,s,hit,anchor)
        rows.append(row)
    return pd.DataFrame(rows).astype({'i':'Int64'}),hits,near


def alerts(b,sent,grid,hits,near,prefix=''):
    rows = []
    last = -100
    for i,s in sent.items():
        c,x,y = b[i,4],b[i+2,1],b[i+12,4]
        path = 1e4*s*(b[i+2:i+13,4]/x-1)
        correct,right = s*(y-x)>0,s*(y-c)>0
        bp = net(x,y,s)
        e,early = hits.get(i,(None,False))
        row = grid.loc[i]
        rows.append(dict(i=i,utc=utc(i),seg=int(row.seg),side=s,score=row[prefix+'score'],
                     cut=row[prefix+'cut'],close=c,entry=x,finish=y,from_signal=right,correct=correct,
                     gross=path[-1],net_bp=bp,positive=bp>0,hit=e is not None,e=e,early=early,
                     overlap=i-last<12,peak_close_bp=path.max(),trough_close_bp=path.min(),
                     cost_loss=correct and bp<=0,lost_on_entry=right and not correct,
                     gained_on_entry=not right and correct,gave_back=not correct and path.max()>=50-1e-8,
                     reason='hit' if e is not None else classify(i,s,near[i],b)))
        last = i
    return pd.DataFrame(rows).astype({'e':'Int64'}) if rows else pd.DataFrame()


def ratio(a,b):
    return a/b if b else np.nan


def metrics(a,ev,side):
    x = a if not len(a) or not side else a[a.side==side]
    y = ev if not side else ev[ev.side==side]
    n,h,m = len(x),y.i.count(),len(y)
    assert h==(x.hit.sum() if n else 0) and y.early.sum()==(x.early.sum() if n else 0)
    return dict(side=side,sent=n,events=m,hits=h,early=y.early.sum(),recall=ratio(h,m),
                unmatched=n-h,false_rate=ratio(n-h,n),missed=m-h,miss_rate=ratio(m-h,m),
                **{name:x[col].mean() if n else np.nan for name,col in
                 [('signal_accuracy','from_signal'),('accuracy','correct'),('gross_bp','gross'),
                  ('net_bp','net_bp'),('positive','positive')]},
                **{name:x[name].sum() if n else 0 for name in
                   ('overlap','lost_on_entry','gained_on_entry','gave_back','cost_loss')})


def stress(b,a):
    if not len(a):
        return
    for s in SIDES:
        p = a if not s else a[a.side==s]
        i,d,y = p.i.to_numpy(int),p.side.to_numpy(int),p.finish.to_numpy(float)
        if not len(i):
            continue
        for delay in (0,5,10):
            x = b[i+1+delay//5,1]
            for fee,slip in COSTS:
                bp = net(x,y,d,fee,slip)
                if (delay,fee,slip)==(5,5,2):
                    np.testing.assert_allclose(bp,p.net_bp,atol=1e-9,rtol=0)
                yield dict(side=s,delay=delay,fee=fee,slip=slip,sent=len(p),
                           accuracy=(d*(y-x)>0).mean(),net_bp=bp.mean(),positive=(bp>0).mean())
