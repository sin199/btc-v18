"""Separate reverse-time first-print lookup, trade crossings, ID bounds and an interval cover proof."""
from collections import Counter
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.archive import check
from spot.source import pinned as historical
from premium.files import dump
from .source import ROOT,verify
from .ticks import portions

LEFT, RIGHT, SPAN = 180000,360000,1800000
N = RIGHT-LEFT+1


def arrivals(rows, start, taker):
    market = rows if taker==0 else rows[rows[:,2]==taker]
    ok = (market[:,0]>=start)&(market[:,0] < start+N-1+10000)
    market = market[ok]
    size = N+9999
    # First index per millisecond, then backward carry of the minimum remaining index.
    timeline = np.full(size,len(market),int)
    np.minimum.at(timeline,market[:,0]-start,np.arange(len(market)))
    idx = np.minimum.accumulate(timeline[::-1])[::-1][:N]
    check(idx.max()<len(market), "missing print at end of observed window")
    picked = market[idx,:2]
    t = picked[:,0]
    lag = t-np.arange(start,start+N)
    check(lag.min()>=0 and lag.max()<10000, "unpriced observation in observed sample")
    risk = np.zeros(N,bool)
    # For each jump bracket, find the first crossing of its start, then mark up to its end.
    for gap in np.flatnonzero(np.diff(rows[:,3])>1):
        a,b = rows[gap:gap+2,0]
        if b<start or a>t[-1]:
            continue
        i = np.searchsorted(t,a)
        j = min(N,b-start+1)
        if i<j:
            risk[i:j] = True
    return picked[:,1],risk


def touch(rows,start,stop,p):
    ticks = rows[(rows[:,0]>=start)&(rows[:,0]<stop)]
    ix = np.flatnonzero(np.abs(ticks[:,1]-p)*500>=p)
    if not len(ix):
        return -1,0,0
    j = ix[0]
    ms = int(ticks[j,0]-start)
    d = int(np.sign(ticks[j,1]-p))
    bucket = (ticks[ix,0]-start)//1000==ms//1000
    tie = bool((np.sign(ticks[ix[bucket],1]-p)!=d).any())
    return ms//1000,0 if tie else d,int(tie)


def cover(items, width, sign):
    """A window starting at s sees [u,v] iff s is in [u-width,v]. Union per signal."""
    edges = Counter({LEFT:0, RIGHT-width+1:0})
    for a,b,z in items:
        for target in [0,1]:
            last = LEFT-1
            for i in np.flatnonzero(z*sign>=target):
                l = max(LEFT,a[i]-width,last+1)
                r = min(RIGHT-width,b[i])
                if l<=r:
                    edges[l]+=1
                    edges[r+1]-=1
                    last=r
    value = best = -len(items)
    for x in sorted(edges):
        if x>RIGHT-width:
            break
        value += edges[x]
        best=max(best,value)
    return best


def prove(path,summary,widths):
    groups=[]
    for _,q in path.groupby("t"):
        groups.append((q.start_ms.to_numpy(),q.end_ms.to_numpy(),q.delta.to_numpy()))
    for item in widths.itertuples():
        w = item.span_s*1000
        check(cover(groups,w,1)==item.max_delta and -cover(groups,w,-1)==item.min_delta, "range envelope")
    for target,limit in enumerate((int(summary.tie_ms),int(summary.positive_ms))):
        check(cover(groups,limit,1)>=target and cover(groups,limit-1,1)<target,"first feasible spread")


def audit(cache,dest):
    verify("LOCK","RESULTS","TRADES","RECEIPT_RESULT","SPREAD_RESULT")
    data = pd.read_csv(ROOT/"spread/individual.csv.gz")
    points = pd.read_csv(ROOT/"receipt/events.csv").set_index(["t","method"])
    oldsummary = pd.read_csv(ROOT/"receipt/summary.csv").set_index("method")
    steps = pd.read_csv(ROOT/"receipt/intervals.csv.gz")
    risk = pd.read_csv(ROOT/"spread/limits.csv").set_index("method")
    widths = pd.read_csv(ROOT/"spread/widths.csv")
    previous = pd.read_csv(historical("tape/locked/inputs.csv")).set_index("t").previous
    log = pd.read_csv(ROOT/"results/ledger.csv.gz")
    log = log.query("model=='O' and window=='primary' and panel=='H'").set_index(["t","lag"])
    names = ["first","aggressor"]
    diff = {s:[] for s in names}
    affected = {s:[] for s in names}
    ties,nread,gaps = 0,0,0
    for t,events in portions(cache):
        nread+=len(events)
        gaps+=int((np.diff(events[:,3])>1).sum())
        d=int(log.loc[(t,180),"direction"])
        for delay in (180,360):
            r=log.loc[(t,delay)]
            mark=t+delay*1000
            pre,_,_ = touch(events,t,mark,int(previous.at[t]))
            first,side,tie = touch(events,mark,mark+SPAN,int(r.entry))
            ties+=tie
            check((r.hit_sec,r.first_side,r.pre_sec)==(first,side,pre),"raw 20bp paths")
        for method in names:
            score=[]
            flag=np.zeros(N,bool)
            for trade in (d,-d):
                who=trade if method=="aggressor" else 0
                entry,bad_a = arrivals(events,t+LEFT,who)
                finish,bad_b = arrivals(events,t+LEFT+SPAN,-who)
                flag |= bad_a | bad_b
                score.append(((finish-entry)*trade>0).astype("int8"))
                if method=="first":
                    for point,delay in [(0,180),(-1,360)]:
                        item=log.loc[(t,delay)]
                        check(item.entry==entry[point] and item.end==finish[point],"tick leg")
            change=score[1]-score[0]
            rec=points.loc[(t,method)]
            check(len(events)==rec.n_ticks and rec.original==d and rec.old_missing==rec.new_missing==0,"raw records")
            check((int((change>0).sum()),int((change<0).sum()),int((change==0).sum()),
                   change.min(),change.max(),change[0],change[-1])==
                  (rec.saved,rec.broke,rec.tie,rec.low,rec.high,rec.d180,rec.d360),"clock totals")
            check(abs(change.mean()-rec["mean"])<1e-12,"clock average")
            part=data[(data.t==t)&(data.method==method)]
            lens=part.end_ms-part.start_ms+1
            check(part.start_ms.iloc[0]==LEFT and part.end_ms.iloc[-1]==RIGHT and
                  np.array_equal(part.start_ms.values[1:],part.end_ms.values[:-1]+1),"clock intervals")
            check(np.array_equal(np.repeat(part.delta.values,lens),change) and
                  np.array_equal(np.repeat(part.flag.values,lens),flag),"per-ms sign and flag")
            diff[method].append(change)
            affected[method].append(flag)
    for method in names:
        x,y = np.stack(diff[method]),np.stack(affected[method])
        check(x.shape==y.shape==(43,N),"domain")
        total=x.sum(0)
        it=steps[steps.method==method]
        check(np.array_equal(np.repeat(it.delta.values,it.total_ms.values),total),"shared lag sums")
        s=oldsummary.loc[method]
        check((total.min(),total.max(),int((total>=1).sum()),int((total==0).sum()),int((total<0).sum()),
               int((x==1).all(1).sum()),int((x==-1).all(1).sum()),x.min(1).sum(),x.max(1).sum())==
              (s.min_delta,s.max_delta,s.improved,s.tied,s.worse,s.always_saved,s.always_broke,
               s.independent_min,s.independent_max),"receipt summary")
        u=risk.loc[method]
        check((y.any(1).sum(),y.any(0).sum(),y.sum(),y.sum(0).max(),
               np.where(y,-1,x).sum(0).min(),np.where(y,1,x).sum(0).max())==
              (u.affected_events,u.affected_lags,u.event_milliseconds,u.max_at_risk,u.low_if_flagged,u.high_if_flagged),
              "identifier bounds")
        prove(data[data.method==method],u,widths[widths.method==method])
    signed = pd.read_csv(ROOT/"trades.csv")
    check(nread==signed.slice_rows.sum(),"slice lengths")
    out=dict(days=len(signed),daily_trades=int(signed.records.sum()),checked_trades=nread,changes=43,
             affected_slice_id_jumps=gaps,receipts=43*N,conventions=2,paired_ms=43*N*2,
             first_touch_checks=86,same_second_ties=ties,widths=len(widths),threshold_checks=8)
    dump(out,dest)
    print(out)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
