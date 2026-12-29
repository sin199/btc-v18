"""Independent denominator from prices, then sweep forward from decisions to events."""
from bisect import bisect_left
from collections import Counter
from pathlib import Path
import sys

import pandas as pd
from onset_clock.audit_wave import denominator,PRIMARY,RECENT
from .base import HERE,WAVES,check,inputs,verify,dump
from .audit_grade import rebuild,rows,compare


def run(folder,dest):
    verify("LOCK","CONTRASTS")
    p,_=inputs(folder)
    expected=pd.read_csv(WAVES)
    pool=rebuild()
    raw=list(rows(HERE/"locked/calls.csv"))
    counts=list(rows(HERE/"coverage/coverage.csv"))
    reports={(r["window"],int(r["lag"]),int(r["edge"]),r["method"],r["group"]):r for r in counts}
    links=list(rows(HERE/"coverage/links.csv.gz"))
    events={(r["window"],int(r["lag"]),int(r["edge"]),int(r["touch"])):r for r in links}
    check(len(reports)==len(counts)==456 and len(links)==len(events),"duplicate reports")
    methods=sorted({r["method"] for r in counts})
    periods={}
    for w,period in [("primary",PRIMARY),("recent",RECENT)]:
        rebuilt=denominator(p,period)
        original=expected[expected.window==w][["anchor","side","touch"]].reset_index(drop=True)
        pd.testing.assert_frame_equal(original,rebuilt,check_exact=True)
        periods[w]=len(rebuilt)
        for lag in (180,360):
            for edge in (0,59):
                times=(rebuilt.touch+1000*edge).tolist()
                used={}
                for rec in raw:
                    if rec["window"]!=w:
                        continue
                    t=int(rec["t"])
                    receipt=t+lag*1000
                    i=bisect_left(times,receipt+300000)
                    if i==len(times) or times[i]>receipt+1800000:
                        continue
                    check(i not in used,"competing alerts")
                    actual=events.pop((w,lag,edge,int(rebuilt.touch.iloc[i])))
                    check(int(actual["anchor"])==int(rebuilt.anchor.iloc[i]) and
                          int(actual["side"])==int(rebuilt.side.iloc[i]) and int(actual["t"])==t and
                          actual["X_reason"]==rec["X_reason"],"matched event")
                    used[i]=t
                    for method in methods:
                        check(int(actual[method])==pool[t].get(method,0),"paired decision")
                for method in methods:
                    for group,d in (("all",0),("up",1),("down",-1)):
                        n=len(rebuilt) if not d else int((rebuilt.side==d).sum())
                        total=Counter()
                        for i,t in used.items():
                            side=int(rebuilt.side.iloc[i])
                            if d and side!=d:
                                continue
                            direction=pool[t].get(method,0)
                            total["aligned" if side==direction else "opposite" if direction else "silent"]+=1
                        accepted=sum(total.values())
                        compare(reports.pop((w,lag,edge,method,group)),dict(total=n,possible=accepted,
                                aligned=total["aligned"],opposite=total["opposite"],silent=total["silent"],
                                outside=n-accepted,missed=n-total["aligned"],recall=total["aligned"]/n),method)
    check(not reports and not events,"missing event records")
    stats=dict(**periods,matched_times=len(links),summaries=len(counts),differences=0)
    dump(stats,dest)
    print(stats)


if __name__=="__main__":
    run(Path(sys.argv[1]),Path(sys.argv[2]))
