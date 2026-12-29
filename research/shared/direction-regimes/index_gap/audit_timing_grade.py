"""Price-first, row-based audit of the timing test. Never use a scoring function or its groupby."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
from decimal import Decimal
import json
from pathlib import Path
import sys

from .audit_grade import rows,reprice,compare,BODY,CASH
from .base import HERE,OLD,check,verify,previous,dump

TEST=HERE/"timing-results"
DELAYS=(180,210,270,360,390)
KEYS=("Z","F","ZB","ZD","O","U","X_on_Z","long","short","fade60")


def events():
    fees=list(rows(OLD/"settlements.csv"))
    clocks=[int(v["event_ms"]) for v in fees]
    check(clocks==sorted(set(clocks)),"unordered settlements")
    return clocks,[Decimal(v["rate"])*Decimal(v["mark"]) for v in fees]


def outcome(p,d):
    change=int(p["end"])-int(p["entry"])
    side=int(p["first_side"])
    hit=int(p["hit_sec"])
    advance=(side!=0 and 300<=hit<1800 and int(p["pre_sec"])==-1)
    success=d*change>0
    first=d*side==1
    opposite=d*side==-1
    return dict(up=d>0,down=d<0,silent=not d,right=success,flat=change==0,first=first,
                opposite=opposite,untied=bool(side),no_hit=hit==-1,tie=hit!=-1 and not side,
                eligible=advance,lead=advance and first,joint=first and success,
                joint_lead=first and success and advance,first_lost=first and not success,
                recovered=opposite and success,pre_move=int(p["pre_sec"])!=-1,
                coin_end=.5 if change else 0.,coin_first=.5 if side else 0.)


def test_group(row,data):
    n=data["n"]
    expected={k:data[k] for k in BODY}
    expected.update(n=n,missing=n-data["priced"]-data["silent"],
                    active_misses=n-data["active_priced"]-data["silent"])
    for field in CASH:
        base=data["active_priced" if field.startswith("active_") else "priced"]
        expected[field]=data[field]/base if base else None
    for field in ("right","first","lead","joint","joint_lead"):
        expected[field+"_rate"]=data[field]/n if n else None
    expected["conditional_first"]=data["first"]/data["untied"] if data["untied"] else None
    compare(row,expected,"aggregate")


def audit_summary(totals,monthly):
    seen=set()
    for path,field,data,count in (("summary.csv","group",totals,380),("monthly.csv","month",monthly,720)):
        keys=set()
        for row in rows(TEST/path):
            key=(row["window"],row["method"],int(row["lag"]),row[field])
            check(key not in keys,"duplicate report")
            keys.add(key)
            test_group(row,data.get(key,Counter()))
        check(len(keys)==count and not (data.keys()-keys),"coverage of tables")
        seen.update(keys)
    counts=totals["primary","Z",180,"all"]
    sizes={f:counts[f] for f in ("n","up","down")}
    m=[v["n"] for k,v in monthly.items() if k[:3]==("primary","Z",180)]
    ends=[totals["primary","Z",lag,g] for g in ("long","short") for lag in (180,360)]
    cap=sizes["n"]>=600
    sides=min(sizes["up"],sizes["down"])>=100
    e=all(x["right"]*10>=x["n"]*7 for x in ends)
    f=all(totals["primary","Z",lag,"all"]["first"]*10>=7*sizes["n"] for lag in (180,360))
    exact=dict(sizes=sizes,months=30,freq=sizes["n"]/30,minimum=min(m) if len(m)==30 else 0,
               maximum=max(m),at_twenty=sum(x>=20 for x in m),size_ok=cap,sides_ok=sides,
               end_ok=e,first_ok=f,all_counts_met=cap and sides and e and f)
    check(exact==json.loads((TEST/"targets.json").read_text()),"wrong thresholds")
    return len(seen)


def check_pairs(pairs):
    metric=["first","right","eligible","lead","joint","joint_lead"]
    common=defaultdict(Counter)
    for (w,k,t),v in pairs.items():
        a,b=v[180],v[360]
        q=common[w,k]
        q.update(n=1,up=a["up"],down=a["down"],silent=a["silent"],
                 eligible_same=a["eligible"] and b["eligible"] and a["side"]==b["side"],
                 changed_first=a["side"]*b["side"]==-1,
                 first_went_wrong=a["first"] and b["opposite"],
                 first_was_wrong=a["opposite"] and b["first"])
        for key in metric:
            q["both_"+key]+=int(a[key] and b[key])
    count=len(common)
    for row in rows(TEST/"common.csv"):
        compare(row,common.pop((row["window"],row["method"])),"delay intersection")
    check(count==20 and not common,"incomplete intersections")
    return count


def split_tables(slots,quotes):
    original={int(v["t"]):v for v in rows(HERE/"locked/calls.csv")}
    gaps=defaultdict(Counter)
    turnover=defaultdict(Counter)
    for t,s in slots.items():
        w=s["window"]
        for l in (180,360):
            q=quotes[t,l]
            old=int(s["old"])
            base=outcome(q,old)
            for ref in ("O","F","ZB","ZD"):
                z=int(s["Z_sent"])!=0
                r=int(s[ref+"_sent"])!=0
                group="both" if z and r else "only_Z" if z else "only_ref" if r else "neither"
                c=turnover[w,l,ref,group]
                c["n"]+=1
                for k in ("right","first","untied","lead","joint","up","down"):
                    c[k]+=base[k]
            if int(original[t]["X_sent"])!=-old:
                continue
            other=outcome(q,-old)
            for group in ("all","touch" if base["untied"] else "none" if base["no_hit"] else "tie"):
                c=gaps[w,l,group]
                c.update(n=1,flat=base["flat"],net_right=int(other["right"])-base["right"],
                         net_first=int(other["first"])-base["first"])
                for tag,result in (("X",other),("old",base)):
                    for k in ("right","first","first_lost","recovered","joint","lead"):
                        c[tag+"_"+k]+=result[k]
    for path,items,cols,n in (("disagreement.csv",gaps,["group"],16),
                              ("turnover.csv",turnover,["reference","group"],64)):
        seen=set()
        for v in rows(TEST/path):
            key=(v["window"],int(v["lag"]),*(v[k] for k in cols))
            check(key not in seen,"duplicate category")
            seen.add(key)
            item=items.pop(key,Counter())
            compare(v,{k:item[k] for k in v if k not in ["window","lag",*cols]},key)
        check(not items and len(seen)==n,"missing categories")


def run(dest):
    verify("TIMING_RESULTS","TIMING_LOCK","LOCK")
    previous("market/quotes.csv.gz","market/quality.csv.gz","settlements.csv")
    slots={int(v["t"]):v for v in rows(HERE/"timing-lock.csv")}
    quotes={(int(q["t"]),int(q["lag"])):q for q in rows(OLD/"market/quotes.csv.gz") if int(q["t"]) in slots}
    flags={int(q["t"]):int(q["flag"]) for q in rows(OLD/"market/quality.csv.gz")}
    clocks,amounts=events()
    required={(t,l,k):int(s[k+"_sent"]) for t,s in slots.items() for l in DELAYS for k in KEYS
              if int(s[("Z" if k in ("X_on_Z","long","short","fade60") else k)+"_sent"])}
    size=len(required)
    totals=defaultdict(Counter)
    monthly=defaultdict(Counter)
    pairs=defaultdict(dict)
    for v in rows(TEST/"ledger.csv.gz"):
        t,l,k=int(v["t"]),int(v["lag"]),v["method"]
        d=required.pop((t,l,k))
        month=datetime.fromtimestamp(t/1000,timezone.utc).strftime("%Y-%m")
        w="recent" if month>="2026-06" else "primary"
        q=quotes[t,l]
        check(int(v["d"])==d and v["window"]==w and all(v[i]==q[i] for i in
              ("entry","entry_ms","end","end_ms","first_side","hit_sec","pre_sec")),"time or price")
        facts=outcome(q,d)
        facts["flag"]=flags[t]
        facts.update(reprice(q,d,clocks,amounts,False))
        facts.update({"active_"+name:z for name,z in reprice(q,d,clocks,amounts,True).items()})
        compare(v,facts,(t,l,k))
        cell={a:b for a,b in facts.items() if b is not None}
        cell["n"]=1
        for group in ("all","long" if d>0 else "short" if d<0 else None,"clean" if not flags[t] else None):
            if group:
                totals[w,k,l,group].update(cell)
        if l in (180,360):
            monthly[w,k,l,month].update(cell)
            pairs[w,k,t][l]=dict(**facts,side=int(q["first_side"]))
    check(not required and len(slots)==1701 and len(quotes)==8505,"incomplete timing evaluation")
    split_tables(slots,quotes)
    report=dict(ledger=size,costs=2*size,report_rows=audit_summary(totals,monthly),
                paired=check_pairs(pairs),disagreements=16,turnover=64,errors=0)
    dump(report,dest)
    print(report)


if __name__=="__main__":
    run(Path(sys.argv[1]))
