"""Recover chronological keys independently, verify raw-day metadata and all six price fields."""
from pathlib import Path
import json
import sys
import numpy as np
from onset_clock.audit_market import aggregate, seen, breach
from paired_impact.early.audit_market import retrieve
from paired_impact.contrast.audit_market import mapping
from paired_impact.independent import read
from .design import ROOT, BEFORE, inputs, check, dump, verify

BASE = 1638316800000
MINUTE = 60000
DAY = 86400000


def audit(cache,tape,proofs,source,market,dest):
    verify("CODE","LOCK","TAPE","DAYS")
    p,_ = inputs(source)
    times = {int(r["t"]) for r in read(ROOT/"locked/calls.csv")}
    calendar = {r["date"]:r for r in read(BEFORE/"selector/integrity/calendar/daily.csv")}
    blocks = retrieve(cache,"NY",times,times,tape,calendar,proofs)
    daily = mapping(market/"daily.csv",["utc"])
    counts = {}
    nday = nrow = nbyte = jumps = 0
    for r in read(tape):
        stamp = int(np.datetime64(r["date"],"D").astype(int))*DAY
        ref = calendar[r["date"]]
        j = (stamp-BASE)//MINUTE
        total = int(p[j:j+1440,6].sum())
        gap = int(r["records"])-total
        check(gap==int(ref["difference"]) and int(r["backwards"])==0,"earlier revision")
        check(daily.pop((stamp,))==dict(utc=stamp,raw=int(r["records"]),minutes=total,
                                        difference=gap), "day gap")
        counts[stamp] = gap
        nday += 1
        nrow += int(r["records"])
        jumps += int(r["jumps"])
        nbyte += int(r["bytes"])
    missed = mapping(market/"differences.csv",["at"])
    quality = mapping(market/"quality.csv",["t"])
    quotes = mapping(market/"quotes.csv.gz",["t","lag"])
    bad = set()
    for t,minute in blocks.items():
        official = p[(t-BASE)//MINUTE]
        raw = aggregate(minute)
        if not np.array_equal(official,raw):
            check(list(missed.pop((t,)).values())==[t,*raw,*official], "local gap")
            bad.add(t)
    values = prices = absent = flagged = trigger = events = paths_with_jump = 0
    for t in sorted(times):
        keys = [t+MINUTE*u for u in range(37)]
        a = np.vstack([blocks[k] for k in keys])
        i = (t-BASE)//MINUTE
        prev = int(p[i-1,3])
        fresh = int(p[i+4,3])
        missing = False
        for k in (90,180,210,270,330,360,390):
            row = quotes.pop((t,k))
            for field,s in [("entry",k),("end",k+1800)]:
                for label,c in [("",0),("_buy",9),("_sell",11)]:
                    actual = seen(a,s,c)
                    check(tuple(row[field+label+j] for j in ("","_ms","_gap"))==actual,
                          (t,k,field,label))
                    values += 1
            absent += not (row["entry"] and row["end"])
            missing |= not (row["entry"] and row["end"])
            check(breach(a[:k],prev)[0]==row["pre_sec"],"prior move")
            check(breach(a[k:k+1800],row["entry"])==(row["hit_sec"],row["first_side"]),"touch")
            check((breach(a[300:390],fresh)[0] if k==390 else -1)==row["refresh_pre_sec"],
                  "later precondition")
            check(row["gap_path"]==int(a[:k+1800,13].any()),"local ID jumps")
            prices += 1
        diff = counts[t//DAY*DAY]
        wrong = len(bad.intersection(keys))
        flag = int(bool(wrong or diff or missing))
        expected = dict(t=t,prior_close=prev,refresh_close=fresh,day_difference=diff,
                        last_day_difference=diff,mismatches=wrong,trigger_mismatch=int(t in bad),
                        gaps=int(a[:,13].sum()),observed=int(a[:,7].sum()),
                        empty_minutes=int((p[i:i+37,4]==0).sum()),missing=int(missing),flag=flag)
        check(quality.pop((t,))==expected,"quality")
        flagged += flag
        trigger += int(t in bad)
        paths_with_jump += bool(expected["gaps"])
        events += expected["observed"]
    check(not any([missed,daily,quotes,quality]) and len(blocks)==37*len(times),"coverage")
    facts = dict(days=nday,records=nrow,selected=events,bytes=nbyte,seconds=len(blocks)*60,
                 minutes=len(blocks),day_count_differences=sum(v!=0 for v in counts.values()),
                 local_mismatches=len(bad),trigger_mismatches=trigger,flagged=flagged,
                 paths=len(times),quotes=prices,no_pair=absent,number_gap_paths=paths_with_jump,
                 first_id_jumps=jumps,backwards=0)
    check(facts==json.loads((market/"facts.json").read_text()),"independent facts")
    dump(dict(**facts,price_timestamp_triplets=values,verified_raw_days=nday,errors=0),dest)
    print(nday,"days",values,"price/time/gap checks",len(bad),"local differences")


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
