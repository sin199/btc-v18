"""Rebuild competing endpoints using only the compact grid and exception ledger."""
from collections import Counter,defaultdict
from pathlib import Path
import sys
import numpy as np

from .audit_grade import rows
from .audit_rank_grade import require_row,T0,MINUTE
from .base import HERE,verify,check,dump

REPORT=HERE/"quote-impact"
SOURCE=HERE/"rank-market"


def decide(a,b,side):
    if not a or not b or a==b:
        return 0
    return int((a<b)==(side==1))


def check_point(trade,bar,sign,flags,day):
    a,b=trade
    x,y=bar
    correct=decide(a,b,sign)
    alt=decide(x,y,sign)
    low=int(flags or not a or not b)
    high=int(day or low)
    return dict(right=correct,candle_right=alt,entry_price=int(x!=a),end_price=int(y!=b),
                changed=int((a,b)!=(x,y)),availability=int(bool(a)!=bool(x) or bool(b)!=bool(y)),
                removed=max(0,correct-alt),added=max(0,alt-correct),missing=int(not a or not b),
                flat=int(bool(a) and a==b),narrow=low,broad=high)


def collect():
    exceptions={int(r["minute_ms"]):int(r["candle_open"]) if int(r["candle_count"])>0 else 0
                for r in rows(SOURCE/"exceptions.csv")}
    suspect={i for i,r in enumerate(rows(SOURCE/"days.csv")) if int(r["records"])!=int(r["candle_trades"])}
    with np.load(SOURCE/"first.npz",allow_pickle=False) as market:
        price,delay=market["price"].tolist(),market["delay"].tolist()
    changed={}
    table=defaultdict(Counter)
    registry=HERE/"rank-lock/decisions.csv.gz"
    references={int(r["control"]) for r in rows(registry) if int(r["control"])}
    for r in rows(registry):
        t=int(r["t"])
        sign=int(r["side"])
        stages=["raw"]
        stages.extend(k for k in ["passed","merged","Z"] if r[k]=="1")
        if r["status"]=="matched":
            stages.append("matched")
        if t in references:
            stages.append("controls")
        for lag in (180,360):
            raw=[]
            candle=[]
            odd=day=False
            for offset in (0,1800000):
                stamp=t+1000*lag+offset
                i,rem=divmod(stamp-T0,MINUTE)
                check(rem==0,"alignment")
                raw.append(0 if delay[i]>=10000 else price[i])
                candle.append(exceptions.get(stamp,price[i]))
                odd|=stamp in exceptions
                day|=i//1440 in suspect
            rec=check_point(raw,candle,sign,odd,day)
            if rec["changed"]:
                changed[t,lag]=dict(r,**rec,lag=lag,entry=raw[0],end=raw[1],entry_open=candle[0],end_open=candle[1])
            weight=dict(n=1,**rec)
            for cls in ["narrow","broad"]:
                weight[cls+"_min"]=min(rec["right"],1-rec[cls])
                weight[cls+"_max"]=max(rec["right"],rec[cls])
            for stage in stages:
                for side in ("all","long" if sign>0 else "short"):
                    table[r["window"],lag,side,stage].update(weight)
    return table,changed


def run(dest):
    verify("PAIR_MARKET","PAIR_LOCK","PAIR_QUALITY_DESIGN","PAIR_QUALITY_RESULTS")
    counts,detail=collect()
    size=len(detail)
    for r in rows(REPORT/"changed.csv"):
        require_row(r,detail.pop((int(r["t"]),int(r["lag"]))))
    check(not detail,"missing exceptions")
    used=set()
    for r in rows(REPORT/"ranges.csv"):
        k=(r["window"],int(r["lag"]),r["side"],r["stage"])
        check(k not in used and k in counts,"group")
        used.add(k)
        require_row(r,dict(counts[k],window=k[0],lag=k[1],side=k[2],stage=k[3]))
    check(len(used)==len(counts)==72,"missing groups")
    seen=set()
    for r in rows(REPORT/"difference.csv"):
        key=r["window"],int(r["lag"]),r["side"]
        check(key not in seen,"duplicate pair group")
        seen.add(key)
        a,b=(counts[(*key,k)] for k in ("matched","controls"))
        n=a["n"]
        check(n==b["n"],"equal samples")
        expected=dict(window=key[0],lag=key[1],side=key[2],n=n,observed=(a["right"]-b["right"])/n,
                      candle=(a["candle_right"]-b["candle_right"])/n)
        for s in ("narrow","broad"):
            lo=a[s+"_min"]-b[s+"_min"]
            expected[s+"_lo"]=(lo-b[s])/n
            expected[s+"_hi"]=(lo+a[s])/n
        require_row(r,expected)
    check(len(seen)==12,"paired coverage")
    total=sum(c["n"] for k,c in counts.items() if k[2:]==("all","raw"))
    check(total==366038,"all clocks")
    result=dict(cases=total,detail=size,groups=len(used),pairs=len(seen),errors=0)
    dump(result,dest)
    print(result)


if __name__=="__main__":
    run(Path(sys.argv[1]))
