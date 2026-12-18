"""W12 historical clock experiment. Decisions are fixed before matching or scoring."""
from collections import defaultdict
from clock12 import (np,pd,tape,grid,clocks,segments,timing,interval,HERE,W10,D,F,Path,read,
                     VENUES,stamp,sys,NY)
from revision12 import reconcile
from audit09 import universe,net,classify
from timing09 import upper_bound

COSTS = [(0,0),(2,0),(5,2),(10,5)]


def times(b,i):
    t = b[np.asarray(i,int),0]+F
    return pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m-%dT%H:%MZ')


def ledger(b,d,lo,hi):
    a = d[d.side!=0].copy().reset_index(drop=True)
    j,s = a.i.to_numpy(int),a.side.to_numpy(int)
    assert (j<hi-12).all() and (np.diff(j)>6).all()
    x,y = b[j+2,1],b[j+12,4]
    ok = (b[j+2,5]>0)&(b[j+12,5]>0)
    # Check the entire execution range against 00, 08 and 16 UTC funding.
    clock = 8*3600000
    assert (b[j+1,0]//clock==(b[j+12,0]+F)//clock).all()
    a['utc'] = times(b,j)
    a['close'] = b[j,4]
    a['entry'] = np.where(b[j+2,5]>0,x,np.nan)
    a['finish'] = np.where(b[j+12,5]>0,y,np.nan)
    a['from_signal'] = np.where(b[j+12,5]>0,s*(y-b[j,4])>0,np.nan)
    a['correct'] = np.where(ok,s*(y-x)>0,np.nan)
    a['gross'] = np.where(ok,1e4*s*(y/x-1),np.nan)
    a['net_bp'] = np.where(ok,net(x,y,s),np.nan)
    a['positive'] = np.where(ok,a.net_bp>0,np.nan)
    a['reverse_bp'] = np.where(ok,net(x,y,-s),np.nan)
    a['priced'] = ok
    np.testing.assert_allclose(a.gross,a.side*a.g9,atol=1e-9)
    return a.drop(columns=['g7','g11','paired','g9','weekday','ready'])


def match(b,d,a,lo,hi):
    events = universe(b,lo,hi)
    assert all(b[i+2,5]>0 for *_,slots in events for i in slots)
    candidates = set(d.loc[d.weekday&d.ready,'i'])
    sent = dict(zip(a.i,a.side))
    rows,hits,near = [],{},defaultdict(list)
    for e,s,f,slots in events:
        for u in range(e-12,e-1):
            near[u].append((e,s,f,slots))
        when = [i for i in slots if i in candidates]
        fired = [i for i in when if i in sent]
        i = next((v for v in fired if sent[v]==s and v not in hits),None)
        early = i is not None and (f-i)*300-15>=600
        if i is not None:
            hits[i] = (e,early)
        reason = ('hit' if i is not None else 'no_window' if not slots else
                  'off_clock_or_missing' if not when else 'below_cost' if not fired else
                  'opposite' if not any(sent[v]==s for v in fired) else 'used')
        rows.append(dict(e=e,side=s,first=f,i=i,slots=len(slots),clock_slot=bool(when),
                         sent_slot=bool(fired),early=early,reason=reason))
    ev = pd.DataFrame(rows).astype({'i':'Int64'})
    ev['utc'] = times(b,ev.e)
    local = pd.to_datetime(b[ev['first'],0]+F,unit='ms',utc=True).tz_convert(NY)
    minute = local.hour*60+local.minute
    ev['start_in_hour'] = (local.weekday<5)&(minute>555)&(minute<=615)
    a['e'] = pd.array([hits[i][0] if i in hits else None for i in a.i],dtype='Int64')
    a['hit'] = a.e.notna()
    a['early'] = [i in hits and hits[i][1] for i in a.i]
    a['reason'] = ['hit' if i in hits else classify(i,s,near[i],b) for i,s in sent.items()]
    assert ev.i.count()==a.hit.sum() and ev.early.sum()==a.early.sum()
    return ev,events


def summarize(d,a,ev,events,side):
    x = a if not side else a[a.side==side]
    y = ev if not side else ev[ev.side==side]
    n,h,m = len(x),int(y.i.count()),len(y)
    assert n and m and x.hit.sum()==h and x.early.sum()==y.early.sum()
    z = x.net_bp.dropna()
    values = d.i.map(x.set_index('i').net_bp)
    assert np.isfinite(values).sum()==len(z)
    metrics = dict(side=side,sent=n,priced=len(z),unpriced=n-len(z),events=m,hits=h,early=y.early.sum(),
                   recall=h/m,false_rate=1-h/n,miss_rate=1-h/m,unmatched=n-h,missed=m-h,
                   accuracy=x.correct.mean(),signal_accuracy=x.from_signal.mean(),gross_bp=x.gross.mean(),
                   net_bp=z.mean(),positive=x.positive.mean(),reverse_bp=x.reverse_bp.mean(),
                   ex_best_bp=(z.sum()-z.max())/(len(z)-1),**interval(values))
    if not side:
        metrics.update(best=upper_bound(x.i,events,False),best_early=upper_bound(x.i,events,True),
                       no_filter_best=upper_bound(d.i[d.weekday&d.ready],events,False),
                       open_events=y.start_in_hour.sum(),open_hits=y[y.start_in_hour].i.count(),
                       other_events=(~y.start_in_hour).sum(),other_hits=y[~y.start_in_hour].i.count())
    return metrics


def pressure(b,a,side):
    x = a if not side else a[a.side==side]
    i,s = x.i.to_numpy(int),x.side.to_numpy(int)
    for delay in (0,5,10):
        j = i+1+delay//5
        ok = (b[j,5]>0)&(b[i+12,5]>0)
        entry,finish = b[j[ok],1],b[i[ok]+12,4]
        for fee,slip in COSTS:
            result = net(entry,finish,s[ok],fee,slip)
            yield dict(side=side,delay=delay,fee=fee,slip=slip,sent=len(i),priced=ok.sum(),
                       net_bp=result.mean(),positive=(result>0).mean(),
                       accuracy=(s[ok]*(finish-entry)>0).mean())


def overlap(k,p,a,e,ref):
    ce,ca = [df[(df.venue==k)&(df.period==p)&(df.method=='Clean')] for df in ref]
    np.testing.assert_array_equal(ce[['utc','side']],e[['utc','side']])
    one,two = set(e.utc[e.early]),set(ce.utc[ce.early])
    full = set(ce.utc[ce.i.notna()])
    e['clean_early'] = e.utc.isin(two)
    e['clean_hit'] = e.utc.isin(full)
    return dict(venue=k,period=p,events=len(e),clean_sent=len(ca),ny_sent=len(a),
                clean_hits=len(full),ny_hits=a.hit.sum(),clean_early=len(two),ny_early=len(one),
                shared=len(one&two),only_ny_early=len(one-two),only_clean_early=len(two-one),
                ny_early_clean_missed=len(one-full),ny_hit_clean_missed=len(set(e.utc[e.i.notna()])-full))


def run(dest):
    assert __debug__ and not dest.exists()
    dest.mkdir(parents=True)
    out = defaultdict(list)
    ref = [read(W10/'results'/(n+'.csv.gz')) for n in ['events','alerts']]
    for k in VENUES:
        source = tape(k)
        for variant in (['archive','revised'] if k=='bn' else ['archive']):
            b = source if variant=='archive' else reconcile(source,HERE/'revisions')
            g = grid(b)
            for p,lo,hi in segments(k,b):
                if variant=='revised' and p!='older':
                    np.testing.assert_array_equal(source[lo-2*D:hi],b[lo-2*D:hi])
                    continue
                meta = dict(venue=k,period=p,variant=variant)
                if p not in ('prior','main'):
                    v = g.iloc[lo:hi][['t','side','ready']].copy()
                    out['decisions'].append(v.assign(**meta))
                d = clocks(b,g,lo,hi)
                out['days'].append(d.assign(**meta))
                if p not in ('prior','main'):
                    out['timing'].extend(dict(**meta,**r) for r in timing(d))
                a = ledger(b,d,lo,hi)
                e,events = match(b,d,a,lo,hi)
                if p in ('prior','main'):
                    out['overlap'].append(overlap(k,p,a,e,ref))
                out['alerts'].append(a.assign(**meta))
                out['events'].append(e.assign(**meta))
                for side in (0,1,-1):
                    out['summary'].append(dict(**meta,**summarize(d,a,e,events,side)))
                    out['stress'].extend(dict(**meta,**r) for r in pressure(b,a,side))
                for dt in (0,15,89,90):
                    n = len(a) if dt<90 else 0
                    out['receipt'].append(dict(**meta,seconds=dt,sent=n,expired=len(a)-n,
                        hits=e.i.count() if n else 0,early=(((e['first']-e.i)*300-dt)>=600).sum() if n else 0))
                print(k,p,variant,len(a),len(events),flush=True)
    for name,tables in out.items():
        if isinstance(tables[0],pd.DataFrame):
            df = pd.concat(tables,ignore_index=True)
            df.to_csv(dest/(name+'.csv.gz'),index=False,compression=dict(method='gzip',mtime=0,compresslevel=6))
        else:
            pd.DataFrame(tables).to_csv(dest/(name+'.csv'),index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
