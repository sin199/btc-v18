"""Independent bucket-wise matching from the original clock records plus a prefix replay check."""
from bisect import bisect_left
from collections import defaultdict
from pathlib import Path
import sys

from .audit_grade import rows
from .base import HERE,OLD,M,DAY,DATES,check,previous,dump,verify

OUT=HERE/"chronology-lock"


def independent():
    previous("locked/states.csv.gz")
    signatures={}
    n=0
    for row in rows(OLD/"locked/states.csv.gz"):
        t=int(row["t"])
        tag=(row["window"],int(row["block"]),int(row["direction"]))
        record=signatures.setdefault(t,[tag,set(),False])
        check(tag==record[0] and row["clock"] not in record[1],"clock conflict")
        record[1].add(row["clock"])
        record[2]|=(int(row["prior"])>=100 and int(row["ge"])<=47)
        n+=1
    series=defaultdict(list)
    for t,(tag,clocks,passed) in signatures.items():
        series[(*tag,"".join(sorted(clocks)))].append((t,passed))
    matches={}
    signals={"P":{},"Q":{}}
    # Enumerate each distinct (fold, side, clock combination) separately.
    for (w,b,side,key),stamps in series.items():
        open_set=set()
        for t,hit in sorted(stamps):
            if hit:
                open_set.add(t)
                anchor=0
                name="P"
            else:
                anchor=max((x for x in open_set if 3600000<=t-x<=604800000),default=0)
                if not anchor:
                    continue
                check(anchor not in matches,"matched twice")
                open_set.remove(anchor)
                matches[anchor]=t
                name="Q"
            signals[name][t]=dict(t=t,block=b,window=w,side=side,clocks=key,arm=name,
                                  age=(t-anchor)//60000 if anchor else 0,anchor=anchor)
    records={}
    kept=set()
    for leg,z in signals.items():
        # Jump to the first minute at least one hour after the latest admission.
        calendar=sorted(z)
        i=prev=0
        while i<len(calendar):
            instant=calendar[i]
            stop=bisect_left(calendar,instant+3600000)
            for here in calendar[i:stop]:
                check(here not in records,"same minute")
                records[here]=dict(z[here],previous=prev if here==instant else instant,kept=int(here==instant))
            if leg=="P":
                kept.add(instant)
            i=stop
            prev=instant
    old={int(r["t"]):int(r["U_sent"]) for r in rows(HERE/"timing-lock.csv")}
    check(all(old[t]==records[t]["side"] for t in kept&old.keys()),"U direction")
    audit=[]
    for t,item in sorted(signals["P"].items()):
        end=DATES[DATES.index(item["block"])+1]
        reason="claimed" if t in matches else "expired" if t+7*DAY<end else "block_end"
        audit.append(dict(t=t,window=item["window"],side=item["side"],claimed_by=matches.get(t,0),status=reason))
    return records,audit,dict(states=n,unique=len(signatures),groups=len(series),claimed=len(matches),
                              earlier_U=len(old),pass_only=len(kept-old.keys()),U_only=len(old.keys()-kept))


def prefixes(chosen):
    # This is a separate regression check of the production selector only.
    # No references to its code are used when forming the independent record set.
    from .chronology_lock import stream,select
    from .audit_rank_grade import CAL
    from datetime import datetime,timezone
    full=stream()
    stamps=[x.t for x in full]
    minute=[x["t"] for x in chosen]
    boundaries=[int(datetime.strptime(m,"%Y-%m").replace(tzinfo=timezone.utc).timestamp())*1000 for m in CAL[1:]]
    boundaries.extend([chosen[0]["t"],chosen[1]["t"],chosen[1]["t"]+M,stamps[-1]+M])
    for until in boundaries:
        end=bisect_left(stamps,until)
        possible=bisect_left(minute,until)
        check(list(select(full[:end]))==chosen[:possible],"prefix "+str(until))
    return len(boundaries)


def run(dest):
    verify("CHRONOLOGY_DESIGN","CHRONOLOGY_LOCK","CHRONOLOGY_LOCK_CODE","TIMING_LOCK")
    calculated,exits,report=independent()
    ordered=[calculated[k] for k in sorted(calculated)]
    counts=defaultdict(lambda:[0,0])
    for file,expected in [("decisions.csv",ordered),("followup.csv",exits)]:
        for item,published in zip(expected,rows(OUT/file),strict=True):
            check({k:str(v) for k,v in item.items()}==published,(file,item["t"]))
            if file=="decisions.csv":
                c=counts[item["window"],item["arm"],str(item["side"])]
                c[0]+=1
                c[1]+=item["kept"]
    for z in rows(OUT/"counts.csv"):
        check(counts.pop((z["window"],z["arm"],z["side"]))==[int(z["size"]),int(z["sum"])],"counts")
    check(not counts,"extra cells")
    report.update(rows=len(ordered),prefixes=prefixes(ordered),errors=0)
    dump(report,dest)
    print(report)


if __name__=="__main__":
    run(Path(sys.argv[1]))
