"""Post-hoc causal counterfactual at exactly the same W08 opportunities."""
import argparse
from collections import defaultdict
from pathlib import Path

from grid import np,pd,read,HERE,PERIODS,market,utc,rematch
from run09 import save,compare
from audit09 import universe,stress,net


def latest(c,i,lag):
    end = i-lag
    assert lag in (0,1) and end>=23
    w = c[end-11:end+1]/c[end-23:end-11]-1
    where = np.flatnonzero(np.abs(w)>=.01-1e-12)
    if not len(where):
        return 0,None
    j = where[-1]
    return int(np.sign(w[j])),int(end-11+j)


def run(source,dest):
    assert __debug__ and not dest.exists()
    rows = read(source/'calls.csv.gz')
    frozen = read(source/'events.csv.gz')
    out = defaultdict(list)
    for k in ('bn','okx'):
        b,*_ = market(k)
        c = b[:,4]
        for period,(start,end) in PERIODS.items():
            events = universe(b,start,end)
            for mode in ('Archive','Clean'):
                base = rows[(rows.venue==k)&(rows.period==period)&(rows.policy==mode)]
                ev = frozen[(frozen.venue==k)&(frozen.period==period)&(frozen.policy==mode)].reset_index(drop=True)
                assert len(ev)==len(events)
                if not len(base):
                    assert not ev.i.notna().any()
                    continue
                i = base.i.to_numpy(int)
                side = base.side.to_numpy(int)
                x,y = b[i+2,1],c[i+12]
                for lag in (0,1):
                    key = dict(venue=k,period=period,base=mode,lag=lag)
                    states = [latest(c,t,lag) for t in i]
                    for t,state in zip(i,states,strict=True):
                        assert latest(c[:t+1],t,lag)==state
                    trend = np.array([d for d,_ in states])
                    against = trend==-side
                    for group,mask in [('opposite',against),('same',trend==side),('none',trend==0)]:
                        g = base[mask]
                        out['groups'].append(dict(**key,group=group,sent=len(g),correct=g.correct.sum(),
                            net_bp=g.net_bp.mean(),hits=g.hit.sum(),early=g.early.sum(),positive=g.positive.sum()))
                    for t,s,(d,j) in zip(i,side,states,strict=True):
                        out['state'].append(dict(**key,i=t,utc=utc(t),original=s,recent=d,last=j,skip=d==-s))
                    for name in ('Skip','Follow'):
                        direction = np.where(against,0 if name=='Skip' else trend,side)
                        use = direction!=0
                        d = direction[use]
                        times = i[use]
                        assert len(d)>0
                        result = rematch(events,dict(zip(times,d)))
                        result['early'] = result.lead_s>=615
                        a = pd.DataFrame(dict(i=times,side=d,finish=y[use],
                            from_signal=d*(y[use]-c[times])>0,correct=d*(y[use]-x[use])>0,
                            net_bp=net(x[use],y[use],d),gross=1e4*d*(y[use]/x[use]-1)))
                        a['positive'] = a.net_bp>0
                        a['hit'] = a.i.isin(result.i)
                        a['early'] = a.i.isin(result.loc[result.early,'i'])
                        pair = compare(k,period,base,a,name,resample=True)
                        pair.update(base=mode,lag=lag,policy=name,original_hits=ev.i.count(),
                            lost=sum(ev.i.notna()&result.i.isna()),gained=sum(ev.i.isna()&result.i.notna()),
                            early_lost=sum(ev.early&~result.early),early_gained=sum(~ev.early&result.early),
                            ex_best_bp=(a.net_bp.sum()-a.net_bp.max())/(len(a)-1))
                        out['paired'].append(pair)
                        for s in (0,1,-1):
                            part = a[a.side==s] if s else a
                            group = result[result.side==s] if s else result
                            n,h = len(part),group.i.count()
                            assert h==part.hit.sum()
                            out['summary'].append(dict(**key,policy=name,side=s,sent=n,events=len(group),
                                hits=h,early=group.early.sum(),recall=h/len(group),miss_rate=1-h/len(group),
                                false_rate=1-h/n if n else np.nan,signal_accuracy=part.from_signal.mean(),
                                accuracy=part.correct.mean(),net_bp=part.net_bp.mean()))
                        out['stress'].extend(dict(**key,policy=name,**x) for x in stress(b,a))
    save(dest,out)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    args = p.parse_args()
    run(args.input,args.output)
