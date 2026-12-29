"""Rebuild the two timelines without touching any forward quote, outcome or score ledger."""
from bisect import bisect_right
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DAY = 86400000
M = 60000
START = 1701388800000
END = 1796083200000
SPLIT = 1780272000000


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def read(path):
    with path.open() as f:
        yield from csv.DictReader(f)


def verify(*names):
    for name in names:
        for line in (HERE/(name+".sha256")).read_text().splitlines():
            digest, rel = line.split(maxsplit=1)
            check(sha256((HERE/rel).read_bytes()).hexdigest() == digest, rel)


def save(path, data):
    with path.open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(data)


def utc(t):
    return datetime.fromtimestamp(t/1000, timezone.utc).isoformat()[:10]


def ranges(d):
    # Previous close through the last allowed 10-second endpoint look-up.
    return {utc(d-M), utc(d+2_110_000-1)}


def run(dest):
    verify("PINS")
    base = ROOT/"margin_clock/locked"
    active = {int(r["block"]): r for r in read(base/"training.csv") if r["age"] == "5"}
    check(len(active) == 6, "half years")
    blocks = sorted(active)
    gaps = {}
    for k, rec in active.items():
        first, last = int(rec["first"]), int(rec["last"])
        gap = (k-last-36*M)//M
        check(k-541*DAY <= first < last and gap >= 1440 and gap == int(rec["gap_minutes"]), "training separation")
        gaps[k] = gap
    locked = [r for r in read(base/"calls.csv") if r["age"] == "5"]
    p_old = {int(r["t"])+M: int(r["side"]) for r in read(ROOT/"index_gap/chronology-lock/decisions.csv")
             if r["arm"] == "P" and r["kept"] == "1"}
    choices = {(int(r["d"]), r["arm"]): r for r in read(ROOT/"margin_swap/choices.csv")}
    accepted, stats = [], {}
    for w in ("primary", "recent"):
        entries = [r for r in locked if r["window"] == w]
        p, j = [sorted(int(r["d"]) for r in entries if r["arm"] == name) for name in "PJ"]
        selected, fallback = set(), set()
        for u, v in zip(p[::2], p[1::2]):
            pos = bisect_right(j, u)
            if pos < len(j) and j[pos] < v:
                selected.add(j[pos])
            else:
                fallback.add(v)
        if len(p) % 2:
            check(bisect_right(j, p[-1]) == len(j), "orphan replacement")
        for r in entries:
            d = int(r["d"])
            a = r["arm"]
            k = blocks[bisect_right(blocks, d)-1]
            check(int(r["b"])+5*M == d and k == int(r["block"]) and r["month"] == utc(d)[:7], "as of")
            check((START if w == "primary" else SPLIT) <= d and
                  d+36*M <= (SPLIT if w == "primary" else END), "window")
            for model in ("X", "B"):
                check(int(r["score_"+model])*int(r[model]) > 0, "forecast")
            if a == "P":
                check(p_old.pop(d) == int(r["O"]), "prior chronology")
            old = choices.pop((d, a))
            check(all(r[field] == old[field] for field in ("window", "month", "X", "B", "O", "fade")), "direction")
            wait = a == "P" and d in p[1::2]
            swap = (a == "P" and d in fallback) or (a == "J" and d in selected)
            check(wait == (old["action"] in ("replaced", "wait")) and
                  swap == (old["action"] in ("offer", "wait")), "independent times")
            if wait or swap:
                accepted.append({key: r[key] for key in ("window", "month", "arm", "d", "block", "b", "X", "B", "fade")}
                                | dict(slot=old["slot"], Wait=int(wait), Swap=int(swap)))
        for key in ("Wait", "Swap"):
            times = sorted(int(r["d"]) for r in accepted if r["window"] == w and r[key])
            check(len(times) == len(p)//2 and all(y-x >= 60*M for x, y in zip(times, times[1:])), "budget")
        stats[w] = dict(issued=len(p)//2, changed=len(selected), shared=len(fallback))
    check(not choices and not p_old and len(accepted) == len({r["d"] for r in accepted}), "one time per call")
    accepted.sort(key=lambda r: int(r["d"]))
    days, review = set(), set()
    for row in accepted:
        days.update(ranges(int(row["d"])))
    for m in sorted({r["month"] for r in accepted}):
        month = [r for r in accepted if r["month"] == m]
        first = next((r for r in month if r["arm"] == "J"), month[0])
        review.update(ranges(int(first["d"])))
    records = [r | {"review": int(r["date"] in review)} for r in read(ROOT/"index_gap/rank-days.csv") if r["date"] in days]
    check(set(r["date"] for r in records) == days and len(records) == len(days), "day receipts")
    dest.mkdir()
    save(dest/"calls.csv", accepted)
    save(dest/"days.csv", records)
    info = dict(windows=stats, slots=len(accepted), days=len(days), independent_days=len(review),
                minutes_separated=list(gaps.values()), bytes=sum(int(r["bytes"]) for r in records),
                trades=sum(int(r["records"]) for r in records))
    (dest/"facts.json").write_text(json.dumps(info, sort_keys=True, indent=2)+"\n")
    print(info)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
