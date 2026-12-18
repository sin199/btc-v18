"""One-to-one scoring, delivery, sensitivity and paired inception-event analysis."""
from base10 import (D,ROOT,N,T,F,W09,SPLITS,read,grid,utc,universe,pd,np)
from audit09 import match,alerts,metrics,stress,ratio
from timing09 import upper_bound


def received(a,e,delay):
    n = len(a) if delay<90 else 0
    hits = e.i.count() if n else 0
    early = int((((e['first']-e.i)*300-delay)>=600).sum()) if n else 0
    return dict(receive_s=delay,sent=n,expired=len(a)-n,hits=hits,early=early,
                early_f1=ratio(2*early,n+len(e)),unmatched=n-hits,
                false_rate=ratio(n-hits,n),miss_rate=ratio(len(e)-hits,len(e)))


def funding(k,b,a):
    f = read(ROOT/'codex-b/data'/(k+'-funding.csv'))
    step = 8*3600000
    slots = (f.ts_ms.to_numpy()+1000)//step*step
    assert (np.abs(f.ts_ms-slots)<=1000).all() and (np.diff(slots)>0).all()
    i = a.i.to_numpy(int)
    start,stop = b[i+2,0],b[i+12,0]+F
    next_time = (start//step+1)*step
    ix = np.searchsorted(slots,next_time).clip(max=len(slots)-1)
    marks = f.mark.to_numpy()[ix]
    # Last five-minute mark at settlement, if the funding archive lacks a mark.
    closing = b[(np.minimum(next_time,stop).astype('int64')-T)//F-1,-1]
    price = np.where(np.isfinite(marks),marks,closing)
    charge = -a.side.to_numpy()*f.rate.to_numpy()[ix]*price*10000/a.entry.to_numpy()
    a['crosses'] = next_time<=stop
    a['funding_bp'] = np.where(a.crosses,np.where(next_time==slots[ix],charge,np.nan),0)
    a['funded_net_bp'] = a.net_bp+a.funding_bp


def paired(period,first,second):
    """Draw the same calendar blocks for both alert and event series."""
    start,stop = SPLITS[period]
    days = (stop-start)//D
    rng = np.random.default_rng(191010)
    draws = ((rng.integers(days,size=(10000,(days+6)//7,1))+np.arange(7))%days)
    draws = draws.reshape(10000,-1)[:,:days]
    def counts(ix):
        return np.bincount((np.asarray(ix,int)-start)//D,minlength=days)[draws].sum(1)
    def f1(a,e):
        den = counts(a.i if len(a) else [])+counts(e.e)
        top = 2*counts(e.loc[e.early,'e'])
        return np.divide(top,den,out=np.full(len(den),np.nan),where=den>0)
    a,e = first
    x,y = second
    assert e.e.equals(y.e) and e.side.equals(y.side)
    delta = f1(x,y)-f1(a,e)
    lo,hi = np.nanquantile(delta,[.0125,.9875])
    old,new = received(a,e,15),received(x,y,15)
    return dict(old_n=len(a),new_n=len(x),old_f1=old['early_f1'],new_f1=new['early_f1'],
                delta=new['early_f1']-old['early_f1'],lo=lo,hi=hi,valid=np.isfinite(delta).sum(),
                hit_gain=(e.i.isna()&y.i.notna()).sum(),hit_loss=(e.i.notna()&y.i.isna()).sum(),
                early_gain=(y.early&~e.early).sum(),early_loss=(e.early&~y.early).sum(),
                hit_ok=new['hits']>=old['hits'],early_ok=new['early']>=old['early'],
                count_ok=new['unmatched']<=old['unmatched'],rate_ok=new['false_rate']<=old['false_rate'],
                budget_ok=len(x)<=1.05*len(a),net_positive=bool(len(x) and x.net_bp.mean()>0))


def schedules(frames,lo,hi):
    for name,frame in frames.items():
        if lo not in frame.index:
            continue
        g = frame.loc[lo:hi-13].copy()
        np.testing.assert_array_equal(g.index,np.arange(lo,hi-12))
        # A missing row is a recorded abstention, never a deletion of an event.
        issued = grid.sent(g[g.valid])
        yield name,g,issued,issued
        if name=='Last':
            alt = g.copy()
            alt['side'] = np.where((g.side!=0)&g.valid,frames['Clean'].loc[g.index,'side'],0)
            calls = {i:int(alt.at[i,'side']) for i in issued if alt.at[i,'side']}
            yield 'Retime',alt,calls,issued


def segment_stats(key,g,a,e,out):
    for seg,group in g.groupby('seg'):
        lo,hi = seg*D,(seg+30)*D
        x = a[a.i.between(lo,hi-1)] if len(a) else a
        y = e[e.e.between(lo,hi-1)]
        out['segments'].append(dict(**key,seg=seg,points=len(group),valid=group.valid.sum(),
            sent=len(x),events=len(y),hits=y.i.count(),early=y.early.sum(),
            unmatched=(~x.hit).sum() if len(x) else 0,accuracy=x.correct.mean() if len(x) else np.nan,
            net_bp=x.net_bp.mean() if len(x) else np.nan))


def analyze(k,b,frames,logs,ready,y,out):
    out['folds'].extend(logs)
    for period,(lo,hi) in SPLITS.items():
        u = universe(b,lo,hi)
        book = {}
        values = pd.DataFrame(index=np.arange(lo,hi-12))
        values.index.name = 'i'
        values['period'] = period
        values['venue'] = k
        for name,g,calls,anchor in schedules(frames,lo,hi):
            key = dict(venue=k,period=period,method=name)
            v = g[g.valid]
            e,hits,near = match(b,u,v,calls,anchor=anchor)
            a = alerts(b,calls,g,hits,near)
            if name=='Last':
                values['last_up'] = g.up
                values['last_down'] = g.down
                values['cut'] = g.cut
                values['ready'] = g.valid.astype(int)
                values['feasible_up'] = ready[values.index,0].astype(int)
                values['feasible_down'] = ready[values.index,1].astype(int)
            values[name] = [calls.get(i,0) for i in g.index]
            if name in ('WithOI','Cross'):
                values[name+'_ready'] = g.valid.astype(int)
            book[name] = (a,e)
            if len(a):
                if period=='main':
                    funding(k,b,a)
                out['alerts'].append(a.assign(**key))
                out['stress'].extend(dict(**key,**r) for r in stress(b,a))
            for side in (0,1,-1):
                m = metrics(a,e,side)
                cut = a if not len(a) or side==0 else a[a.side==side]
                m['early_f1'] = ratio(2*m['early'],m['sent']+m['events'])
                m['early_recall'] = ratio(m['early'],m['events'])
                if len(cut):
                    m['ex_best_bp'] = ratio(cut.net_bp.sum()-cut.net_bp.max(),len(cut)-1)
                    if period=='main':
                        m['funding_missing'] = cut.funding_bp.isna().sum()
                        m['crossings'] = cut.crosses.sum()
                        m['funded_bp'] = cut.funded_net_bp.mean(skipna=False)
                out['summary'].append(dict(**key,**m))
            out['events'].append(e.assign(**key))
            for delay in (0,15,89,90):
                out['delivery'].append(dict(**key,**received(a,e,delay)))
            out['timing'].append(dict(**key,points=len(g),ready=len(v),sent=len(a),
                   raw=((v.side!=0)&(v.score>=v.cut)).sum(),hits=len(hits),early=e.early.sum(),
                   possible=(e.early_slots>0).sum(),any_side=upper_bound(calls,u,False),
                   any_side_early=upper_bound(calls,u,True)))
            segment_stats(key,g,a,e,out)
        out['decisions'].append(values.reset_index())
        if period in ('main','prior'):
            for old,new in [('Clean','Last'),('Clean','Retime'),('Any','Last'),('Price','Last'),
                            ('Last','Cross'),('NoOI','WithOI')]:
                if new in book:
                    out['pairs'].append(dict(venue=k,period=period,base=old,candidate=new,
                                             **paired(period,book[old],book[new])))
        if period in grid.PERIODS:
            base = read(W09/'results/summary.csv')
            row = base[(base.venue==k)&(base.period==period)&(base.policy=='Clean')&(base.side==0)].iloc[0]
            check = metrics(*book['Clean'],0)
            for col in ('sent','events','hits','early','accuracy','net_bp','false_rate','miss_rate'):
                np.testing.assert_allclose(row[col],check[col],atol=1e-8,rtol=0,equal_nan=True)
        print(k,period,'replayed',flush=True)
