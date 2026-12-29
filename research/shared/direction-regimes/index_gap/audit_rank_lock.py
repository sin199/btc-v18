"""Check every control choice without the matching engine or any evaluation prices."""
from bisect import bisect_right
from collections import Counter,defaultdict
from pathlib import Path
import sys

from .audit_grade import rows
from .base import HERE,OLD,DAY,M,check,previous,verify,dump


def run(output):
    previous("locked/states.csv.gz")
    verify("PAIR_LOCK","LOCK","TIMING_LOCK")
    merged={int(v["t"]):int(v["Z_sent"]) for v in rows(HERE/"timing-lock.csv")}
    states=defaultdict(list)
    for row in rows(OLD/"locked/states.csv.gz"):
        states[int(row["t"])].append(row)
    failed=defaultdict(list)
    pending=set()
    sent={}
    raw={}
    for stamp,g in sorted(states.items()):
        tag=(g[0]["block"],g[0]["direction"],"".join(sorted(r["clock"] for r in g)))
        check(all((r["block"],r["direction"],r["window"])==(tag[0],tag[1],g[0]["window"]) for r in g),
              "inconsistent key")
        hit=any(int(r["prior"])>=100 and int(r["ge"])<48 for r in g)
        local=any(r["reason"]=="send" for r in g)
        if hit:
            sent[stamp]=tag
        else:
            failed[tag].append(stamp)
            pending.add(stamp)
        raw[stamp]=(tag,g[0]["window"],int(hit),int(local))
    match={}
    used=set()
    for t,key in sent.items():
        cut=bisect_right(failed[key],t-60*M)
        chosen=0
        reason="no_predecessor"
        for j in range(cut-1,-1,-1):
            q=failed[key][j]
            if q in used:
                continue
            if q<t-7*DAY:
                reason="too_old"
                break
            chosen=q
            check(chosen in pending and 60*M<=t-chosen<=7*DAY,"pair distance")
            pending.remove(chosen)
            used.add(chosen)
            reason="matched"
            break
        match[t]=(chosen,reason)
    groups=Counter()
    previous_t=-1
    for obs in rows(HERE/"rank-lock/decisions.csv.gz"):
        t=int(obs["t"])
        check(t>previous_t,"sorted ledger")
        previous_t=t
        tag,w,passed,local=raw.pop(t)
        check((obs["block"],obs["side"],obs["clocks"])==tag and obs["window"]==w,"row key")
        check((int(obs["passed"]),int(obs["local"]),int(obs["merged"]),int(obs["Z"]))==
              (passed,local,int(t in merged),int(bool(merged.get(t)))),"stages")
        c,label=match.get(t,(0,"rejected"))
        check(int(obs["control"])==c and obs["status"]==label,"selection bias")
        groups[w,obs["side"],label]+=1
    check(not raw and len(used)==sum(v for k,v in groups.items() if k[2]=="matched"),"coverage")
    for r in rows(HERE/"rank-lock/counts.csv"):
        check(groups.pop((r["window"],r["side"],r["status"]))==int(r["n"]),"selection totals")
    check(not groups,"unvisited cells")
    report=dict(states=sum(map(len,states.values())),timestamps=len(states),matched=len(used),
                rank_passed=len(sent),unmatched=len(sent)-len(used),reused=0,errors=0)
    dump(report,output)
    print(report)


if __name__=="__main__":
    run(Path(sys.argv[1]))
