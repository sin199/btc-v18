"""Descriptive only. Reads the fixed ledger; no new choices or thresholds."""
from collections import defaultdict
from datetime import datetime,timezone
from math import fsum, isclose
from pathlib import Path
import sys

import numpy as np

from collect import TEST, DAY, START, F
from feed import records,table


def avg(rows):
    seq = list(rows)
    return fsum(seq)/len(seq) if seq else None


def date(t):
    return datetime.fromtimestamp(t/1000,timezone.utc).date().isoformat()


def net(x,y,s):
    return ((y-x)*s*1e4-7*(x+y))/x


def main(inputs,frozen,results,dest):
    assert __debug__
    bars = np.load(inputs/"bars.npy",allow_pickle=False)
    prediction = {int(r["T"]):r for r in records(frozen/"predictions.csv.gz")}
    folds,cuts,compare,errors,timing,detail = [],[],[],[],[],[]
    for index,period in enumerate(("A","B")):
        start = TEST+index*168*DAY
        book = defaultdict(dict)
        for r in records(results/period/"ledger.csv"):
            if r["state"]=="priced":
                book[int(r["block"])][r["arm"]] = r
        paid = {block:float(g["plus"]["net"]) for block,g in book.items() if "plus" in g}
        for k in range(6):
            left = start+k*28*DAY
            x = [v for b,v in paid.items() if left<=b<left+28*DAY]
            folds.append((period,index*6+k,date(left),len(x),sum(z>0 for z in x),avg(x),
                          fsum(x)))
        top = sorted(paid,key=lambda t:(-paid[t],t))[:5]
        removed = [("best5",top)]
        for length in (7,28):
            chunks = [[t for t in paid if j<=(t-start)//DAY<j+length] for j in range(0,168,length)]
            best = max(chunks,key=lambda c:fsum(paid[t] for t in c))
            removed.append((f"best{length}d",best))
        for label,skip in removed:
            remaining = [v for b,v in paid.items() if b not in skip]
            cuts.append((period,label,len(skip),fsum(paid[t] for t in skip),len(remaining),
                         avg(remaining),";".join(map(str,sorted(skip)))))
        common = [t for t in paid if {"P","S","J"}<=book[t].keys()]
        compare.append((period,len(common),*(avg(float(book[t][k]["net"]) for t in common)
                                              for k in ("P","S","J"))))
        diffs,lag = [],[]
        for b in sorted(paid):
            row = book[b]["plus"]
            t = int(row["T"])
            s = int(row["side"])
            p = prediction[t]
            u,d,c,j = map(float,(p["U"],p["D"],p["P"],p["J"]))
            a = s*(u-d)/2
            m = (u+d)/2
            g = float(row["gross"])
            h = int(g>0)-int(g<0)
            e1 = (h-c)*m
            e2 = h*(abs(g)-m)-a
            assert isclose(g-j,e1+e2,abs_tol=1e-9)
            diffs.append((j,g,c*m,a,e1,e2))
            entry,exit = float(row["entry"]),float(row["close"])
            late = row["late_net"]
            delta_in = delta_out = None
            if late:
                i = (t-START)//F
                alt = net(bars[i+2,0],exit,s)
                delta_in = alt-paid[b]
                delta_out = float(late)-alt
                right = s*(bars[i+7,3]-bars[i+2,0])>0
                assert isclose(float(late),net(bars[i+2,0],bars[i+7,3],s),abs_tol=1e-9)
                lag.append((paid[b],float(late),delta_in,delta_out,
                            int(h<=0 and right),int(h>0 and not right)))
            detail.append((period,b,t,s,j,g,paid[b],e1,e2,late,delta_in,delta_out))
        errors.append((period,len(diffs),*(avg(x) for x in zip(*diffs))))
        timing.append((period,len(lag),*(avg(x) if k<4 else sum(x)
                                       for k,x in enumerate(zip(*lag)))))
    dest.mkdir()
    table(dest/"folds.csv","segment fold start n profitable net_bp sum_bp",folds)
    table(dest/"cuts.csv","segment remove dropped removed_sum remaining net_bp blocks",cuts)
    table(dest/"same_blocks.csv","segment n P_net S_net J_net",compare)
    table(dest/"error.csv","segment n estimated realized symmetric asymmetry direction_error magnitude_error",errors)
    table(dest/"lag.csv","segment n net5 net10 entry_effect end_effect to_right to_wrong",timing)
    table(dest/"detail.csv","segment block T side estimate realized net direction_error magnitude_error "
          "late_net entry_effect end_effect",detail)


if __name__=="__main__":
    main(*map(Path,sys.argv[1:]))
