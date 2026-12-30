"""Check exact content of overlapping windows, count unique trades and date the last usable option event."""
from hashlib import sha256
from pathlib import Path
from statistics import median
import csv
import gzip
import sys

from .archive import contract, forward, normalize
from .common import A, C, D, FIRST, DAY, M, Q, ensure, slots, verify, write_json, write_rows


def eligible(r):
    expiry, strike, _ = contract(r[2])
    return (not r[-1] and DAY <= expiry-r[0] <= 30*DAY and
            20*abs(strike-r[5]) <= r[5])


def run(cache, source, dest):
    verify("ORIGIN", "CAPTURE", "SOURCE")
    with gzip.open(source/"minutes.csv.gz", "rt") as stream:
        table = {(int(r.pop("h")), int(r["start"])): r for r in csv.DictReader(stream)}
    unique, facts, ids = {}, {}, {}
    windows = {}
    raw_n = 0
    for h in slots():
        batch = sorted(map(normalize, forward(cache/"asc", h-30*M, h, [])))
        buckets = {t: [] for t in range(h-30*M, h, M)}
        for r in batch:
            minute = r[0]//M*M
            ensure(ids.setdefault(r[1], minute) == minute, "trade changed minute")
            buckets[minute].append(r)
        raw_n += len(batch)
        for start, rows in buckets.items():
            fingerprint = sha256(repr(rows).encode("ascii")).hexdigest()
            ensure(unique.setdefault(start, fingerprint) == fingerprint, "overlap mismatch")
            summary = table.pop((h, start))
            ensure(facts.setdefault(start, summary) == summary and int(summary["n"]) == len(rows),
                   "overlap aggregates")
        latest = [r for r in batch if r[0] >= h-15*M]
        selected = [r for r in latest if eligible(r)]
        partition = "train" if h+M < A else "primary" if h+M < C else "recent"
        windows[h] = dict(h=h, d=h+M, partition=partition, raw=len(latest), accepted=len(selected),
                          calls=sum(v[2].endswith("-C") for v in selected),
                          puts=sum(v[2].endswith("-P") for v in selected),
                          age_raw_ms=h+M-latest[-1][0] if latest else "",
                          age_ok_ms=h+M-selected[-1][0] if selected else "")
    ensure(not table and len(ids) == sum(int(v["n"]) for v in facts.values()), "distinct total")
    totals = {k: sum(int(r[k]) for r in facts.values()) for k in
              ("n", "call_n", "put_n", "outside_term", "outside_strike", "special")}
    totals.update(minutes=len(unique), overlapping_minutes=len(slots())*30-len(unique),
                  extra_observations=raw_n-len(ids), overlaps_inconsistent=0)
    with (Q/"lock/calls.csv").open() as f:
        schedules = [(r["clock"], int(r["h"])) for r in csv.DictReader(f) if FIRST <= int(r["d"]) < D]
    out = []
    for clock in ("P", "Q", "union"):
        times = sorted({h for typ, h in schedules if typ == clock or clock == "union"})
        for season in ("train", "primary", "recent"):
            v = [windows[t] for t in times if windows[t]["partition"] == season]
            check = dict(clock=clock, partition=season, n=len(v), no_data=sum(not i["raw"] for i in v),
                         no_accepted=sum(not i["accepted"] for i in v), both_types=sum(
                             bool(i["calls"] and i["puts"]) for i in v),
                         median_events=median(i["accepted"] for i in v))
            for term in ("raw", "ok"):
                ages = sorted(i["age_"+term+"_ms"] for i in v if i["age_"+term+"_ms"] != "")
                ensure(ages and M < min(ages) <= max(ages) <= 16*M, "event age")
                check["median_"+term+"_ms"] = median(ages)
                check["p90_"+term+"_ms"] = ages[(9*len(ages)+9)//10-1]
                check[term+"_older_5m"] = sum(a > 5*M for a in ages)
            out.append(check)
    dest.mkdir()
    write_json(dest/"unique.json", totals)
    write_rows(dest/"ages.csv.gz", windows.values())
    write_rows(dest/"coverage.csv", out)
    print(totals)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
