"""Offline W13 replay. All scoring and grouping occur after generation."""
from collections import defaultdict
from source13 import (np,pd,sys,Path,F,D,VENUES,flows,inputs,periods,funding,flow_sha)
from signal13 import decisions,dense
from pair13 import paired
from audit09 import net,universe,match,classify

METHODS = ('Price','Absorb','Agree','Flip')


def utc(b,j):
    return pd.to_datetime(b[np.asarray(j,int),0]+F,unit='ms',utc=True).strftime('%Y-%m-%dT%H:%MZ')


def ledger(b,d,f,events,lo,method):
    v = d[d.ready].set_index('i')
    view = pd.DataFrame(dict(side=v[method],score=abs(v.ret_bp),cut=14-1e-8,seg=lo//D))
    sent = view[view.side!=0].side.to_dict()
    e,hits,near = match(b,events,view,sent)
    e['utc'] = utc(b,e.e)
    e['reason'] = e.reason.replace({'missing':'outside_or_missing','below_or_tie':'abstain'})
    e = e.drop(columns=['seg','early_reason'])
    a = d[d[method]!=0].copy().reset_index(drop=True)
    a['side'] = a[method]
    a = a.drop(columns=list(METHODS))
    i,s = a.i.to_numpy(int),a.side.to_numpy(int)
    a['hit'] = a.i.isin(hits)
    a['e'] = pd.array([hits[j][0] if j in hits else None for j in i],dtype='Int64')
    a['early'] = [j in hits and hits[j][1] for j in i]
    a['result'] = ['hit' if j in hits else classify(j,side,near[j],b) for j,side in zip(i,s)]
    ok = (b[i+2,5]>0)&(b[i+12,5]>0)
    x,y = b[i+2,1],b[i+12,4]
    a['priced'] = ok
    a['close'] = b[i,4]
    a['entry'] = np.where(b[i+2,5]>0,x,np.nan)
    a['finish'] = np.where(b[i+12,5]>0,y,np.nan)
    a['from_signal'] = np.where(b[i+12,5]>0,(y-b[i,4])*s>0,np.nan)
    a['correct'] = np.where(ok,(y-x)*s>0,np.nan)
    a['gross'] = np.where(ok,1e4*s*(y/x-1),np.nan)
    a['net_bp'] = np.where(ok,net(x,y,s),np.nan)
    step = 8*3600000
    slot = (b[i+2,0].astype('int64')//step+1)*step
    charge = f.reindex(slot)
    crosses = slot<=b[i+12,0]+F
    a['settle_ms'] = np.where(crosses,slot,np.nan)
    a['mark_source'] = np.where(crosses,charge.fallback.fillna('unknown'),'none')
    a['funding_bp'] = np.where(crosses,-s*charge.rate.to_numpy()*charge.mark.to_numpy()*10000/x,0.)
    a['funded_bp'] = a.net_bp+a.funding_bp
    return a,e


def summary(a,e,side):
    x = a[a.side==side] if side else a
    y = e[e.side==side] if side else e
    n,m,h = len(x),len(y),int(y.i.count())
    assert h==x.hit.sum() and x.early.sum()==y.early.sum()
    z = x[x.priced]
    p = z.net_bp
    return dict(side=side,sent=n,priced=len(z),unpriced=n-len(z),events=m,hits=h,early=y.early.sum(),
                unmatched=n-h,missed=m-h,recall=h/m,false_rate=1-h/n if n else np.nan,
                miss_rate=1-h/m,signal_accuracy=x.from_signal.mean(),accuracy=z.correct.mean(),
                gross_bp=z.gross.mean(),net_bp=p.mean(),positive=(p>0).mean(),
                ex_best_bp=(p.sum()-p.max())/(len(z)-1) if len(z)>1 else np.nan,
                crossings=z.settle_ms.count(),funding_unknown=z.funding_bp.isna().sum(),
                funded_bp=z.funded_bp.mean(skipna=False),known_n=z.funded_bp.count(),
                funded_known_bp=z.funded_bp.mean())


def stress(b,a,side):
    x = a[a.side==side] if side else a
    i,s = x.i.to_numpy(int),x.side.to_numpy(int)
    for delay in [0,5,10]:
        start = i+1+delay//5
        ok = (b[start,5]>0)&(b[i+12,5]>0)
        for fee,slip in [(0,0),(2,0),(5,2),(10,5)]:
            result = net(b[start[ok],1],b[i[ok]+12,4],s[ok],fee,slip)
            yield dict(side=side,delay=delay,fee=fee,slip=slip,priced=len(result),
                       net_bp=result.mean() if len(result) else np.nan)


def subsets(a,period):
    fields = dict(hour=a.hour)
    if period=='early':
        fields['year'] = a.year
    if period=='recent':
        fields['oi'] = np.select([a.oi_change>0,a.oi_change<0,a.oi_change==0],
                                 ['up','down','flat'],'missing')
    for kind,labels in fields.items():
        for val,x in a.groupby(labels):
            yield dict(kind=kind,value=val,sent=len(x),priced=x.net_bp.count(),hits=x.hit.sum(),
                       early=x.early.sum(),accuracy=x.correct.mean(),net_bp=x.net_bp.mean())


def run(dest):
    assert __debug__ and not dest.exists()
    source = flows()
    out = defaultdict(list)
    for k in VENUES:
        b,buy = inputs(k,source[k])
        f = funding(k,b)
        out['sources'].append(dict(venue=k,sha256=flow_sha(source[k]),rows=len(source[k]),
                                  missing=np.isnan(source[k][:,-1]).sum()))
        for period,lo,hi in periods(k,b):
            events = universe(b,lo,hi)
            for lag in ([1] if period=='lab90' else [1,2]):
                who = dict(venue=k,period=period,lag_min=lag*5)
                d = decisions(k,b,buy,lo,hi,lag)
                out['slots'].append(d.assign(**who))
                if period!='lab90' and lag==1:
                    out['decisions'].append(dense(b,buy,d,lo,hi).assign(**who))
                for method in METHODS:
                    key = dict(**who,method=method)
                    a,e = ledger(b,d,f,events,lo,method)
                    out['alerts'].append(a.assign(**key))
                    out['events'].append(e.assign(**key))
                    for side in (0,1,-1):
                        out['summary'].append(dict(**key,**summary(a,e,side)))
                        out['stress'].extend(dict(**key,**r) for r in stress(b,a,side))
                    out['subsets'].extend(dict(**key,**r) for r in subsets(a,period))
                    for dt in [0,15,89,90]:
                        n = len(a) if dt<90 else 0
                        out['receipt'].append(dict(**key,seconds=dt,sent=n,expired=len(a)-n,
                            hits=e.i.count() if n else 0,early=(((e['first']-e.i)*300-dt)>=600).sum() if n else 0))
                    if method=='Price':
                        test,groups = paired(a,lo,hi)
                        out['tests'].append(dict(**who,**test))
                        out['strata'].extend(dict(**who,**r) for r in groups)
                    if method=='Absorb':
                        assert test['absorb_n']==a.priced.sum()
                        np.testing.assert_allclose(test['net_bp'],a.net_bp.mean(),atol=1e-8)
                print(who,flush=True)
    dest.mkdir(parents=True)
    for name,rows in out.items():
        if isinstance(rows[0],pd.DataFrame):
            pd.concat(rows,ignore_index=True).to_csv(dest/(name+'.csv.gz'),index=False,
                        compression=dict(method='gzip',mtime=0,compresslevel=6))
        else:
            pd.DataFrame(rows).to_csv(dest/(name+'.csv'),index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
