"""Independent vectorized price thresholds and alert-first assignment for the V16 timing ledger."""
from collections import Counter
import csv
from pathlib import Path
from datetime import datetime, timezone
from statistics import median
import sys
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view as slide

here = Path(sys.argv[1]).resolve()
src = Path(sys.argv[2]).resolve()
def read(p):
    with p.open(encoding="utf8") as f:
        return list(csv.DictReader(f))

def as_utc(ms):
    return datetime.fromtimestamp(int(ms)/1000,timezone.utc).strftime("%Y-%m-%dT%H:%MZ")

for sample, start, end in [('history','2022-01-01 00:00','2025-12-16 00:00'),
                           ('reference','2026-01-18 08:00','2026-12-16 00:00')]:
    if sample == "history":
        raw = np.load(src/'inputs/candles.npz')['perp']
        closes = np.arange(len(raw),dtype='timedelta64[5m]')+np.datetime64('2021-03-01T00:05')
        opens, prices, vol = closes.astype('datetime64[ms]').astype('int64')-300000, raw[:,3],raw[:,4]
    else:
        cols = np.fromfile(src.parents[1]/'binance.bin',dtype="<f8").reshape(-1,10)
        opens,prices,vol = cols[:,0].astype('int64'), cols[:,4],cols[:,5]
    begin, stop = [np.datetime64(t).astype('datetime64[ms]').astype('int64') for t in (start,end)]
    use = (opens+300_000>=begin)&(opens+300_000<=stop)
    ts, cents, v = opens[use]+300_000,(prices[use]*100+.5).astype('int64'),vol[use]
    assert ts[0]==begin and ts[-1]==stop and np.all(np.diff(ts)==300_000)
    # Every possible issue needs 1 + 72 + 288 + 12 subsequent bars.
    ok = slide(v>0,374).all(axis=1)
    pivots = np.flatnonzero(ok)+73
    prior = slide(cents,24)[pivots-24]
    future = slide(cents,288)
    candidates=[]
    for s,mask in [(1,prior.min(axis=1)>cents[pivots]),(-1,prior.max(axis=1)<cents[pivots])]:
        candidates_s = pivots[mask]
        for origin in range(0, len(candidates_s), 4000):
            batch = candidates_s[origin:origin+4000]
            anchor = s*cents[batch]
            touched = anchor + (cents[batch]+49)//50
            paths = s*future[batch+1]
            threshold = paths >= touched[:,None]
            first = np.argmax(threshold,axis=1)
            reached = np.any(threshold,axis=1)
            no_cross = ((paths<anchor[:,None])&(np.arange(288)<first[:,None])).sum(axis=1)==0
            hit = batch+first+1
            hold = s*cents[hit+12] >= anchor+(7*cents[batch]+499)//500
            accepted = reached&hold&no_cross
            candidates.extend(zip(batch[accepted],hit[accepted],[s]*sum(accepted)))
    events=[]
    for i,j,s in sorted(candidates):
        if not events or i>events[-1][1]+12:
            events.append((i,j,s))
    alerts = [r for r in read(here/'alerts.csv') if r['sample']==sample]
    signals = [r for r in read(src/'results/signals.csv') if r['sample']==sample and r['model']=='Trend']
    waves = [r for r in read(here/'events.csv') if r['sample']==sample]
    summary = next(r for r in read(here/'summary.csv') if r['sample']==sample)
    assert len(alerts)==len(signals) and len(events)==len(waves)
    taken, kinds = {}, Counter()
    for alert,signal in zip(alerts,signals):
        a=np.searchsorted(ts,int(signal['t']))+1
        assert alert['decision']==as_utc(ts[a-1]) and alert['arrival']==as_utc(ts[a])
        assert alert['side']==signal['s'] and alert['trigger']==signal['trigger'] and alert['t']==signal['t']
        eligible = [(i,j,s) for i,j,s in events if a+3<=i<=a+72 and i not in taken]
        following = [(i,j,s) for i,j,s in events if i<=a<j]
        if a-1>=len(ok):
            kind='boundary'
        elif not ok[a-1]:
            kind='zero_volume'
        elif eligible:
            kind='early'
            i,j,s=eligible[0]
            taken[i]=(as_utc(ts[a]),signal['s'])
        elif following:
            kind='follow'
            (i,j,s),=following
        else:
            kind='unmatched'
        assert alert['kind']==kind
        if kind in ('early','follow'):
            assert alert['pivot']==as_utc(ts[i]) and int(alert['lead_min'])==5*(i-a)
            assert int(alert['correct'])==int(s==int(signal['s']))
            kinds[kind+('_correct' if s==int(signal['s']) else '_wrong')]+=1
        else:
            assert alert['correct']==alert['pivot']==alert['lead_min']==''
            kinds[kind]+=1
    for r,(i,j,s) in zip(waves,events):
        assert r['side']==str(s) and (r['arrival'],r['called'])==taken.get(i,('',''))
        for k,idx in [('pivot',i),('hit',j),('check',j+12)]:
            assert r[k]==as_utc(ts[idx]) and int(r[k+'_cents'])==cents[idx]
    n=len(alerts)-kinds['boundary']-kinds['zero_volume']
    values=dict(all_signals=len(signals), events=len(events), missed=len(events)-len(taken),eligible=n,
                zero_pivot_slots=np.count_nonzero(~ok), first_pivot=as_utc(ts[73]),last_pivot=as_utc(ts[-301]),
                precision=f"{kinds['early_correct']/n:.6f}",recall=f"{kinds['early_correct']/len(events):.6f}")
    for name,side in [('up',1),('down',-1)]:
        values[name+'_events']=sum(s==side for i,j,s in events)
        values[name+'_correct']=sum(s==side and i in taken and taken[i][1]==str(side) for i,j,s in events)
    for k in summary.keys()-{'sample'}:
        assert str(values.get(k,kinds[k]))==summary[k],(k,values,kinds)
    print('verified',sample,len(waves),len(alerts),n,values)
    times=[int(r['lead_min']) for r in alerts if r['kind']=='early' and r['correct']=='1']
    print('correct early median',median(times))
    print('first correct early',next(r for r in alerts if r['kind']=='early' and r['correct']=='1'))
