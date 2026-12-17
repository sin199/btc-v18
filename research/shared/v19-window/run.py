"""Offline replay and matched comparisons. No exchange requests or account actions."""
import argparse
from collections import defaultdict
from pathlib import Path
from itertools import product
import subprocess

from model import (A02, BASE, D, F, HERE, MODELS, N, ROOT, START, T,
                   inputs, issue, net, targets)
import numpy as np
import pandas as pd

DELAYS = (0,5,10)
COSTS = ((5,2),(2,0),(10,0),(10,5))
SIDES = {'all':0,'long':1,'short':-1}


def settlements(k,bars):
    old = pd.read_csv(ROOT/f'codex-b/data/{k}-funding.csv')
    edge = pd.read_csv(ROOT/'codex-b/versions/last-funding.csv')
    extra = pd.read_csv(HERE/'inputs/settlements.csv')
    raw = pd.concat([old,edge[edge.venue==k],extra[extra.venue==k]],ignore_index=True)
    step = 96*F
    slots = (np.rint(raw.ts_ms.to_numpy()/step)*step).astype('int64')
    assert np.max(abs(slots-raw.ts_ms))<=1000 and (np.diff(slots)==step).all()
    slot = ((slots-T)//F-1)
    take = (slot>=START)&(slot<len(bars))
    times = slot[take]
    np.testing.assert_array_equal(times,np.arange(START+95,len(bars),96))
    marked = raw.mark.to_numpy()[take]
    if k=='okx':
        missing = ~np.isfinite(marked)
        assert (times[missing]<N).all()
        prices = np.memmap(ROOT/'okx.bin',dtype='<f8',mode='r',shape=(N,9))
        marked[missing] = prices[times[missing],-1]
    assert np.isfinite(marked).all()
    cash = np.zeros(len(bars))
    cash[times] = marked*raw.rate.to_numpy()[take]
    return np.r_[0,np.cumsum(cash)]


def measure(b,grid,name,universe,cash):
    g = grid.loc[grid[name]!=0].copy()
    i,s = g.i.to_numpy(),g[name].to_numpy(dtype=int)
    assert (np.diff(i)>6).all()
    entry,finish = b[i+2,1],b[i+12,4]
    cost = net(entry,finish,s)
    out = pd.DataFrame(dict(i=i,t=b[i,0].astype('int64')+F,s=s,seg=g.seg.to_numpy(),
          high=g.high.to_numpy(),trending=g.trending.to_numpy(),entry=entry,finish=finish,
          right=s*(finish-b[i,4])>0,delayed=s*(finish-entry)>0,gross_bp=s*(finish/entry-1)*10000,
          net_bp=cost,funded_bp=cost-1e4*s*(cash[i+13]-cash[i+2])/entry))
    sent = dict(zip(i,s))
    matched,rows = {},[]
    for e,d,first,window in universe:
        early_slots = [j for j in window if j+2<=first]
        valid_slots = [j for j in early_slots if j in grid.index]
        chosen = next((j for j in window if sent.get(j)==d and j not in matched),None)
        if chosen is not None:
            matched[chosen] = (e,first-chosen>=2)
        reason = ('early' if chosen is not None and first-chosen>=2 else
                  'no_window' if not early_slots else 'missing' if not valid_slots else
                  'absent' if not any(j in sent for j in valid_slots) else
                  'opposite' if not any(sent.get(j)==d for j in valid_slots) else 'used')
        rows.append(dict(e=e,d=d,first=first,hit=chosen is not None,early=reason=='early',
                         i=chosen,minutes_before=(first-chosen)*5 if chosen is not None else None,
                         reason=reason,possible=len(early_slots),usable=len(valid_slots)))
    events = pd.DataFrame(rows,columns=['e','d','first','hit','early','i','minutes_before','reason','possible','usable'])
    # All-miss days otherwise infer object columns for the missing match coordinates.
    events = events.astype({'i':'float64','minutes_before':'float64'})
    out['hit'] = out.i.isin(matched.keys())
    out['early'] = out.i.isin([j for j,v in matched.items() if v[1]])
    out['event'] = out.i.map({j:v[0] for j,v in matched.items()}).astype('Int64')
    assert out.hit.sum()==events.hit.sum() and out.early.sum()==events.early.sum()
    return out,events


def divide(x,y):
    return x/y if y else np.nan


def stats(a,e):
    n,h,early = len(a),int(e.hit.sum()),int(e.early.sum())
    return dict(n=n,events=len(e),hits=h,early=early,early_rate=divide(early,len(e)),
                recall=divide(h,len(e)),miss_rate=divide(len(e)-h,len(e)),
                unmatched=int(n-a.hit.sum()),false_rate=divide(n-a.hit.sum(),n),
                accuracy=a.right.mean(),delayed_accuracy=a.delayed.mean(),
                gross_bp=a.gross_bp.mean(),net_bp=a.net_bp.mean(),funded_bp=a.funded_bp.mean())


def log_method(b,a,e,table,tag,days):
    table['alerts'].append(a.assign(**tag))
    table['events'].append(e.assign(**tag))
    for label,s in SIDES.items():
        alerts = a[a.s==s] if s else a
        events = e[e.d==s] if s else e
        key = dict(**tag,side=label)
        table['summary'].append(dict(**key,**stats(alerts,events)))
        for day in days:
            part = alerts[alerts.seg==day]
            ev = events[(events.e>=day*D)&(events.e<(day+30)*D)]
            table['periods'].append(dict(**key,seg=day,**stats(part,ev)))
        for delay,(fee,slip) in product(DELAYS,COSTS):
            vals = net(b[alerts.i.to_numpy()+1+delay//5,1],alerts.finish.to_numpy(),
                       alerts.s.to_numpy(),fee,slip)
            table['stress'].append(dict(**key,delay=delay,fee=fee,slip=slip,
                                         n=len(vals),net_bp=vals.mean() if len(vals) else np.nan))
    for high,trend in product([False,True],repeat=2):
        r = a[(a.high==high)&(a.trending==trend)]
        table['regimes'].append(dict(**tag,high=high,trend=trend,n=len(r),
                    early=r.early.sum(),hits=r.hit.sum(),accuracy=r.right.mean(),net_bp=r.net_bp.mean()))


def compare(logs,k,phase,table):
    for method,(a,e) in logs.items():
        for base in ('Neutral','Window'):
            old,ref = logs[base]
            np.testing.assert_array_equal(e.e,ref.e)
            table['changes'].append(dict(venue=k,phase=phase,method=method,baseline=base,
                new_early=(e.early&~ref.early).sum(),lost_early=(ref.early&~e.early).sum(),
                new_hits=(e.hit&~ref.hit).sum(),lost_hits=(ref.hit&~e.hit).sum(),
                new_alerts=(~a.i.isin(old.i)).sum(),lost_alerts=(~old.i.isin(a.i)).sum(),
                flipped=(a.set_index('i').s*old.set_index('i').s<0).sum()))
    if phase!='archive':
        return
    a,e = logs['Window']
    old,ref = logs['Neutral']
    delta = e.early.astype(int)-ref.early.astype(int)
    days = e.e.to_numpy()//D-275
    rng = np.random.default_rng(190101)
    draw = ((rng.integers(0,90,(10000,13,1))+np.arange(7))%90).reshape(10000,-1)[:,:90]
    n = np.bincount(days,minlength=90)[draw].sum(1)
    num = np.bincount(days,weights=delta,minlength=90)[draw].sum(1)
    diffs = num[n>0]/n[n>0]
    lo,hi = np.quantile(diffs,[.0125,.9875])
    flags = dict(timing=len(diffs)>=9900 and lo>0,coverage=e.hit.sum()>=ref.hit.sum(),
                 count=len(a)<=1.05*len(old),unmatched=(~a.hit).sum()<=(~old.hit).sum(),
                 rate=(~a.hit).mean()<=(~old.hit).mean())
    table['tests'].append(dict(venue=k,delta=delta.mean(),lo=lo,hi=hi,valid=len(diffs),
            **flags,passed=all(flags.values()),net_positive=a.net_bp.mean()>0))


def study():
    table = defaultdict(list)
    for k in ('bn','okx'):
        b,mask = inputs(k)
        cash = settlements(k,b)
        for phase,start,end,days in [('archive',START,N,[275,305,335]),('extra',N,N+D,[365])]:
            print(k,phase,flush=True)
            frame,folds = issue(k,b[:end],mask[:end],days)
            table['folds'].extend(folds)
            grid = frame.set_index('i',drop=False)
            grid.index.name = None
            all_rows = frame.set_index('i').reindex(range(start,end-12))
            all_rows['ready'] = all_rows.choice.notna()
            table['decisions'].append(all_rows.reset_index().assign(venue=k,phase=phase))
            universe = [row for row in targets(b[:,4],b[:,1],end) if row[0]>=start+12]
            logs = {}
            for name in (BASE if phase=='archive' else ['Neutral'])+MODELS:
                tag = dict(venue=k,phase=phase,method=name)
                logs[name] = measure(b,grid,name,universe,cash)
                log_method(b,*logs[name],table,tag,days)
            compare(logs,k,phase,table)
    return table


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    out = parser.parse_args().output
    for wd,manifest in [(ROOT,'CHECKSUMS'),(A02,'SHA256SUMS'),(HERE,'INPUTS.sha256'),
                        (ROOT/'codex-b','SHA256SUMS'),(ROOT/'codex-b/versions','SHA256SUMS')]:
        subprocess.run(['sha256sum','--quiet','-c',manifest],cwd=wd,check=True)
    if out.exists():
        raise FileExistsError('Use a new output directory')
    tables = study()
    out.mkdir(parents=True)
    for name,rows in tables.items():
        data = pd.DataFrame(rows) if isinstance(rows[0],dict) else pd.concat(rows,ignore_index=True)
        compress = name in ('decisions','alerts','events')
        dest = out/(name+('.csv.gz' if compress else '.csv'))
        data.to_csv(dest,index=False,float_format='%.16g',
                    compression={'method':'gzip','mtime':0} if compress else None)
    print(pd.DataFrame(tables['tests']).to_string(index=False))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    main()
