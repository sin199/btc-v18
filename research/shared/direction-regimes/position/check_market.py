"""Independent market audit. Reconstruct the second grid and wave calendar without using scores."""
from bisect import bisect_left
from pathlib import Path
import sys
import pandas as pd
import numpy as np

from first_move.verify_market import settle
from first_move.train import candles
from near.archive import pinned,check
from premium.arrival.verify import alternate
from premium.tape import windows
from premium.files import dump, require_files, START, WINDOWS, MIN
from spot.prints.collect import windows as prior
from .source import ROOT,verify

BACK = ROOT.parent
OFFSETS = np.arange(180,361)
READ = ["lag","entry","end","entry_ms","end_ms","hit_sec","side"]
FUND = 480*MIN


def rebuild(bars,window):
    lower, stop = [(v-START)//MIN for v in WINDOWS[window]]
    kept = {}
    for part in np.array_split(np.arange(lower,stop-30,5),30):
        v = bars[part[:,None]+np.arange(31)]
        good = v[:,:,4].min(1)>0
        x = v[:,0,0]
        dx = v[:,30,0]-x
        move = np.abs(dx)*1000>=2*x
        higher = v[:,:30,1]*1000>=x[:,None]*1002
        lower_hit = v[:,:30,2]*1000<=x[:,None]*998
        crossed = higher|lower_hit
        sec = np.argmax(crossed, axis=1)
        for i in np.flatnonzero(good & move & (sec>=5) & crossed.any(1)):
            side = int(higher[i,sec[i]])-int(lower_hit[i,sec[i]])
            if side*dx[i]>0:
                kept.setdefault(int(part[i]+sec[i]),(int(part[i]),side))
    last = -60
    result = []
    for hit,(at,side) in sorted(kept.items()):
        if hit-last>=60:
            result.append((START+at*MIN,side,START+hit*MIN))
            last = hit
    return result


def verify_waves(k,v):
    ref = pd.read_csv(BACK/"premium/market/waves.csv.gz")
    totals = {}
    tables = pd.read_csv(ROOT/"results/recall.csv")
    groups = 0
    for name in ["primary","recent"]:
        nodes = rebuild(k,name)
        selected = ref[ref.window==name]
        check(nodes==list(selected[["anchor","side","touch"]].itertuples(index=False,name=None)), "wave calendar")
        totals[name] = len(nodes)
        touch = [w[2] for w in nodes]
        sign = np.array([w[1] for w in nodes])
        for row in tables[tables.window==name].itertuples():
            z = v[(v.panel==row.panel)&(v.window==name)]
            chosen = np.zeros(len(nodes),int)
            for t,d in zip(z.t,z[row.model],strict=True):
                instant = t+1000*(row.lag-row.edge)
                j = bisect_left(touch, instant+5*MIN)
                if j<len(touch) and touch[j]<=instant+30*MIN:
                    check(chosen[j]==0,"wave reuse")
                    chosen[j]=d
            use = (sign==1 if row.side=="long" else sign==-1 if row.side=="short" else sign!=0)
            answers = chosen[use]*sign[use]
            check(len(answers)==row.waves and (answers>0).sum()==row.hit and (answers<0).sum()==row.wrong
                  and (answers==0).sum()==row.missing and abs(row.recall-row.hit/row.waves)<1e-12, "wave tallies")
            groups+=1
    return dict(waves=totals,recall_rows=groups)


def market_paths(cache):
    ts,x = prior(cache/"hcache",pinned("spot/prints/rollup.csv"),"perp",2170)
    for t,series in zip(ts,x,strict=True):
        yield t,series
    del x
    frame,x = windows(cache/"tape")
    for t,series in zip(frame.t,x,strict=True):
        yield t,series


def audit(cache, dest):
    verify("LOCK","RESULTS")
    require_files("MARKET","ARRIVAL_GRID","H_CHECK","RECEIPTS")
    k = candles(cache/"market")
    fees = settle(cache/"market")
    v = pd.read_csv(ROOT/"locked/votes.csv.gz")
    out = verify_waves(k,v)
    grid = pd.read_csv(BACK/"premium/arrival/grid.csv.gz").set_index("t")
    table = pd.read_csv(ROOT/"results/ledger.csv.gz",float_precision="round_trip")
    refs = table[table.model=="O"].set_index(["t","lag"])
    observed = set()
    needed = set(v.t)
    paths = {}
    carry = {}
    for t,x in market_paths(cache):
        if t not in needed:
            continue
        check(t not in observed,"duplicated curve")
        observed.add(t)
        evidence = alternate(x,t)
        check(np.array_equal(evidence,grid.loc[t,READ].values),"entire price grid")
        paths[t] = np.where((evidence[:,1]>0)&(evidence[:,2]>0),np.sign(evidence[:,2]-evidence[:,1]),0)
        price = k[(t-START)//MIN-1,3]
        before = np.flatnonzero(((x[:,2]*500>=501*price)|(x[:,3]*500<=499*price))&(x[:,7]>0))
        for i in [0,-1]:
            lag,a,b,u,w,sec,d = map(int,evidence[i])
            first = int(before[0]) if len(before) and before[0]<lag else -1
            row = refs.loc[(t,lag)]
            check((a,b,first,sec,d)==(row.entry,row.end,row.pre_sec,row.hit_sec,row.first_side),
                  "raw exposure and endpoints")
            enter = t+lag*1000
            event = (enter//FUND+1)*FUND
            applies = event<=enter+30*MIN
            check(applies==row.funded,"rate timestamp")
            carry[t,lag] = fees[event] if applies else 0.
    check(observed==needed and len(table)==len(refs)*6, "complete coverage")
    errors = []
    for row in table.itertuples():
        q = refs.loc[(row.t,row.lag)]
        for col in ("entry","end","pre_sec","hit_sec","first_side"):
            check(getattr(row,col)==q[col],"per-arm prices")
        check(row.priced and not row.missing and row.full and row.entry>0 and row.end>0,"market completeness")
        a,b,d = row.entry,row.end,row.direction
        paid = d*carry[row.t,row.lag]*1e6/a
        gross = (b-a)*d*10000/a
        regular = gross-paid-7*(a+b)/a
        stress = gross-paid-15*(a+b)/a
        check((regular>0)==row.positive and row.funded==q.funded,"net sign")
        errors.append(max(abs(gross-row.gross_bp),abs(paid-row.funding_bp),
                          abs(regular-row.net_bp),abs(stress-row.stress_bp)))
    check(max(errors)<1e-8,"nominal basis point calculation")
    trace = pd.read_csv(ROOT/"results/seconds.csv.gz")
    timing = pd.read_csv(ROOT/"results/delay.csv")
    for loc in timing.itertuples():
        subset = v[(v.panel==loc.panel)&(v.window==loc.window)]
        correct = np.stack([paths[t]==int(d) for t,d in zip(subset.t,subset[loc.model],strict=True)])
        hits = correct.sum(axis=0)
        all_good = int(np.all(correct,axis=1).sum())
        all_bad = int(np.all(~correct,axis=1).sum())
        rec = trace[(trace.panel==loc.panel)&(trace.window==loc.window)&(trace.model==loc.model)]
        check(np.array_equal(rec.lag, OFFSETS) and np.array_equal(hits,rec.right),"receipt seconds")
        check((len(subset),hits.min(),hits.max(),all_good,all_bad,len(subset)-all_good-all_bad,
               int((correct[:,0]&correct[:,-1]).sum()))==
              (loc.n,loc.low,loc.high,loc.stable_right,loc.stable_wrong,loc.varying,loc.both),"stability")
    out.update(anchors=len(paths),price_paths=len(paths)*len(OFFSETS),settled=int(refs.funded.sum()),
               rows=len(table),delays=len(trace),max_bp_error=max(errors))
    dump(out,dest)
    print(out)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
