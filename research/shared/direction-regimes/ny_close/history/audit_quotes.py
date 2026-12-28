"""Independently scan the original minute CSV and the two per-day second streams."""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile
import json
import sys
import numpy as np

from onset_clock.audit_market import aggregate, seen, breach
from paired_impact.contrast.audit_market import mapping
from paired_impact.independent import read
from .audit_calls import roster
from .sources import files
from ..design import verify, check, dump, M, DAY


def original(folder,wanted):
    by_day = Counter()
    bars = {}
    for month in sorted({day[:7] for day,_,_ in roster()}):
        with ZipFile(folder/("perp-"+month+".zip")) as z:
            with z.open(z.namelist()[0]) as f:
                for line in f:
                    if not line[:1].isdigit():
                        continue
                    a = line.split(b",")
                    t = int(a[0])
                    by_day[t//DAY] += int(a[8])
                    if t not in wanted:
                        continue
                    scaled = [Decimal(a[j].decode())*(100 if j<5 else 1000) for j in (1,2,3,4,5,9)]
                    item = list(map(int,scaled))
                    check(item==scaled and t not in bars,"minute precision")
                    bars[t] = item+[int(a[8])]
    return by_day,bars


def run(cache,parts,tape,market,dest):
    verify("HISTORY_TAPE","HISTORY_QUOTE_CODE")
    meta = {r["period"]:r["sha256"] for r in files(cache) if r["kind"]=="trades"}
    calendar = defaultdict(list)
    wanted = set()
    for day,_,t in roster():
        calendar[day].append(t)
        wanted.update(t+j*M for j in range(-1,37))
    days,bars = original(cache,wanted)
    check(set(bars)==wanted,"missing historical minutes")
    tape_rows = {r["date"]:r for r in read(tape)}
    totals = {r["date"]:r for r in read(market/"daily.csv")}
    gaps = mapping(market/"differences.csv",["at"])
    quality = mapping(market/"quality.csv",["t"])
    quotes = mapping(market/"quotes.csv.gz",["t","lag"])
    stats = Counter(dict.fromkeys(("archives","records","selected","bytes","jumps","seconds",
                      "minutes","local_differences","triggers","days_with_difference","flagged",
                      "gap_windows","paths","unpriced"),0))
    from hashlib import sha256
    for d,anchors in calendar.items():
        with np.load(parts/(d+".npz"),allow_pickle=False) as z:
            matrix = z["x"]
            info = json.loads(str(z["info"]))
        row = tape_rows.pop(d)
        check({k:str(v) for k,v in info.items()}==row,"tape row")
        check(len(anchors)==2 and matrix.shape==(4440,14) and
              sha256(matrix.tobytes()).hexdigest()==row["seconds_sha"]==row["decimal_sha"] and
              info["sha256"]==meta.pop(d) and info["backwards"]==0,"decoder manifests")
        count = days[(date.fromisoformat(d)-date(1970,1,1)).days]
        delta = info["records"]-count
        z = totals.pop(d)
        check(list(map(int,(z["records"],z["minutes"],z["difference"])))==
              [info["records"],count,delta],"day total")
        stats.update({k:info[k] for k in ("records","bytes","jumps","seconds")})
        stats.update(archives=1,days_with_difference=int(bool(delta)))
        for t,block in zip(anchors,np.split(matrix,2),strict=True):
            for c in (0,9,11):
                valid = block[:,c]>0
                check(np.array_equal((block[valid,c]-t)//1000,np.flatnonzero(valid)),"trade second")
            wrong = []
            for j,a in enumerate(np.split(block,37)):
                at = t+j*M
                actual = aggregate(a).tolist()
                if actual!=bars[at]:
                    check(list(gaps.pop((at,)).values())==[at,*actual,*bars[at]],"minute difference")
                    wrong.append(j)
            absent = 0
            for lag in (180,360):
                q = quotes.pop((t,lag))
                for name,v in (("entry",lag),("end",lag+1800)):
                    check(seen(block,v,0)==(q[name],q[name+"_ms"],q[name+"_gap"]),"price endpoint")
                check(breach(block[:lag],bars[t-M][3])[0]==q["pre_sec"],"pre-move")
                check(breach(block[lag:lag+1800],q["entry"])==(q["hit_sec"],q["first_side"]),
                      "earliest touch")
                check(int(block[:lag+1800,13].any())==q["gap_path"],"numbering")
                absent += int(not q["entry"] or not q["end"])
            bad = int(bool(wrong or absent or delta))
            counts,jumps = int(block[:,7].sum()),int(block[:,13].sum())
            check(quality.pop((t,))==dict(t=t,day_difference=delta,mismatches=len(wrong),
                  trigger=int(0 in wrong),gaps=jumps,observed=counts,missing=int(bool(absent)),
                  flag=bad),"quality row")
            stats.update(minutes=37,paths=2,selected=counts,local_differences=len(wrong),
                         triggers=int(0 in wrong),unpriced=absent,flagged=bad,gap_windows=int(jumps>0))
    check(not any((meta,tape_rows,totals,gaps,quality,quotes)),"unmatched record")
    check(dict(stats)==json.loads((market/"facts.json").read_text()),"market totals")
    out = dict(**stats,checked_prices=stats["paths"]*2,errors=0)
    dump(out,dest)
    print(out)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
