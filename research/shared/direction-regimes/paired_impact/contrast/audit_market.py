"""Use day/minute addressing instead of path concatenation, then check all six marks."""
from hashlib import sha256
from pathlib import Path
import json
import sys

import numpy as np
from onset_clock.audit_market import aggregate, breach, seen
from ..early.audit_market import retrieve
from ..independent import HOME, OLD, read, demand, output, verify_files

ROOT = HOME/"contrast"
D = HOME/"early"
EPOCH = 1638316800000
MIN = 60000
DAY = 1440*MIN


def mapping(path, keys):
    result = {}
    for r in read(path):
        k = tuple(int(r[f]) for f in keys)
        demand(k not in result, "repeated price")
        result[k] = {a:int(b) for a,b in r.items()}
    return result


def audit(source, proofs, cache, tape, market, dest):
    verify_files(ROOT, "LOCK")
    verify_files(D, "MARKET")
    fp = source/"perp.npy"
    demand(sha256(fp.read_bytes()).hexdigest()==json.loads((OLD/"months.json").read_text())["hashes"]["perp.npy"], "bars")
    p = np.load(fp, mmap_mode="r", allow_pickle=False)
    all_t = {int(r["t"]) for r in read(ROOT/"locked/roster.csv")}
    prev = {int(r["t"]) for r in read(D/"locked/roster.csv.gz")}
    old = all_t & prev
    extra = all_t - prev
    demand(len(extra) == 249, "new times")
    quotes = mapping(market/"quotes.csv.gz",["t","lag"])
    flags = mapping(market/"quality.csv.gz",["t"])
    missing = {(x,k) for x in all_t for k in (180,360)}
    demand(quotes.keys() == missing and flags.keys() == {(t,) for t in all_t}, "coverage")
    for name, out, idx in [("quotes",quotes,["t","lag"]),("quality",flags,["t"])]:
        fixed = mapping(D/"market"/(name+".csv.gz"),idx)
        for k in list(out):
            if k[0] in old:
                demand(out.pop(k)==fixed[k], ("old",k))
    calendar = {r["date"]:r for r in read(HOME/"selector/integrity/calendar/daily.csv")}
    paths = retrieve(cache, "new", extra, extra, tape, calendar, proofs)
    gaps = {int((np.datetime64(d,"D")-np.datetime64("1970-01-01","D")).astype(int))*DAY:
            int(r["difference"]) for d,r in calendar.items()}
    daily = mapping(market/"day.csv",["utc"])
    for r in read(tape):
        start = int((np.datetime64(r["date"],"D")-np.datetime64("1970-01-01","D")).astype(int))*DAY
        n = int(r["records"])
        demand(daily.pop((start,)) == dict(utc=start, raw=n, minutes=n-gaps[start],
                                             difference=gaps[start]), "day sum")
    mismatch = mapping(market/"mismatch.csv",["at"])
    bad = set()
    for time, block in paths.items():
        row = p[(time-EPOCH)//MIN]
        actual = aggregate(block)
        if np.any(row != actual):
            expected = mismatch.pop((time,))
            demand(list(expected.values()) == [time,*actual,*row], "reconstructed minute")
            bad.add(time)
    checks = unavailable = 0
    for t in sorted(extra):
        minutes = [t+k*MIN for k in range(37)]
        a = np.vstack([paths[m] for m in minutes])
        j = (t-EPOCH)//MIN
        prev_close = int(p[j-1,3])
        absent = False
        for lag in (180,360):
            r = quotes.pop((t,lag))
            for mark, offset in [("entry",lag), ("end",lag+1800)]:
                for name, col in [("",0),("_buy",9),("_sell",11)]:
                    got = tuple(r[mark+name+b] for b in ("","_ms","_gap"))
                    demand(seen(a, offset, col) == got, "mark value or timestamp")
                    checks += 1
                    absent |= not col and not got[0]
            unavailable += int(not r["entry"] or not r["end"])
            demand(breach(a[:lag], prev_close)[0] == r["pre_sec"], "before")
            demand(breach(a[lag:lag+1800], r["entry"]) == (r["hit_sec"],r["first_side"]), "first side")
            demand(int(a[:lag+1800,13].any()) == r["gap_path"], "trade sequence")
        n = len(bad.intersection(minutes))
        v,w = gaps[t//DAY*DAY],gaps[minutes[-1]//DAY*DAY]
        expected = dict(t=t, prior_close=prev_close, day_difference=v, last_day_difference=w,
            mismatches=n, trigger_mismatch=int(t in bad), gaps=a[:,13].sum(), observed=a[:,7].sum(),
            empty_minutes=int((p[j:j+37,6]==0).sum()), missing=int(absent), flag=int(bool(v or w or n or absent)))
        demand(flags.pop((t,)) == expected, "revisions")
    demand(not flags and not quotes and not daily and not mismatch, "unverified records")
    output(dict(reused=len(old)*2, new_pairs=len(extra)*2, new_prices=checks, missing=unavailable,
                minutes=len(paths), different=len(bad), errors=0), dest)


if __name__=="__main__":
    audit(*map(Path, sys.argv[1:]))
