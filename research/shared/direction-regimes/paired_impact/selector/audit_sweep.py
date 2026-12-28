"""Independent UTC second walk, direct integer comparisons and decimal cash, keyed by t."""
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np

from onset_clock.audit_market import seen, breach
from ..audit_probes import chunks, decode
from ..independent import HOME, OLD, AVERAGES, read, demand, verify_files, Funding, output, buckets, same

ROOT = HOME/"selector"
TESTS = ("first", "right", "early", "positive", "stress_positive")


def paths(root):
    with gzip.open(root/"marks.npy.gz", "rb") as f:
        a = np.load(f, allow_pickle=False)
    demand(a.dtype == np.int64 and a.shape[1:] == (181,7), "shape")
    return a


def reload_marks(folder):
    verify_files(ROOT, "CHOICES")
    fresh = paths(folder)
    order = [int(r["t"]) for r in read(ROOT/"locked/roster.csv") if r["take_M"] == "False"]
    demand(order == sorted(set(order)) and len(order) == len(fresh) == 1266, "new times")
    return dict(zip(order, fresh, strict=True))


def audit_raw(cache, tape, minutes, folder, report):
    verify_files(ROOT, "DAYS")
    new = reload_marks(folder)
    plans = chunks(new.keys())
    prices = {}
    info = {row["date"]:row for row in read(ROOT/"days.csv")}
    src = {row["date"]:row for row in read(tape)}
    demand(info.keys() == plans.keys() == src.keys(), "days")
    for d, schedule in plans.items():
        demand(info[d]["sha256"] == src[d]["sha256"], d)
        data = decode(d, schedule, cache, src[d])
        prices.update(zip(schedule, data, strict=True))
    fp = minutes/"perp.npy"
    demand(sha256(fp.read_bytes()).hexdigest() == json.loads(
           (OLD/"months.json").read_text())["hashes"]["perp.npy"], "perp")
    bars = np.load(fp, mmap_mode="r", allow_pickle=False)
    count = missing_in = missing_out = 0
    for t, grid in new.items():
        path = np.vstack([prices[t//1000+key] for key in range(0,2220,60)])
        last = int(bars[(t-1638316800000)//60000-1,3])
        first, _ = breach(path[:360], last)
        for dt in range(180,361):
            x, start, _ = seen(path, dt, 0)
            y, stop, _ = seen(path, dt+1800, 0)
            trigger = first if first < dt else -1
            after = breach(path[dt:dt+1800], x)
            demand(tuple(grid[dt-180]) == (x,start,y,stop,trigger,*after), (t,dt))
            count += 1
            missing_in += int(x == 0)
            missing_out += int(y == 0)
    output(dict(anchors=len(new), minutes=len(prices), receipts=count, missing_start=missing_in,
                missing_end=missing_out, prices_checked=count*2, mismatches=0), report)


def one(marks, sign, settlements):
    for delay, (x, a, y, b, pre, h, side) in enumerate(marks.tolist(), 180):
        values = settlements.result(a,x,b,y,sign).copy()
        early = (pre < 0 and h in range(300,1800) and side == sign and values["right"] == 1)
        values.update(first=int(side == sign and x > 0), early=int(early), pre_move=int(pre >= 0),
                      first_wrong=int(side == -sign and x > 0), first_fast=int(h in range(300)),
                      tie=int(side == 0 and h != -1), no_entry=int(x == 0),
                      no_touch=int(h == -1 and x != 0))
        yield delay, {k:v for k,v in values.items() if v is not None}


def values(item, column):
    if column in AVERAGES:
        return item[column]/item["priced"] if item["priced"] else None
    return item[column]


def audit_scores(folder, scores, report):
    verify_files(HOME, "JITTER")
    new = reload_marks(folder)
    original = [int(r["t"]) for r in read(HOME/"stagger/locked/selected.csv")]
    old = dict(zip(original, paths(HOME/"marks"), strict=True))
    demand(not old.keys() & new.keys() and len(old) == 1655, "distinct t")
    records = {(int(r["t"]),r["method"]):r for r in read(scores/"individual.csv.gz")}
    demand(len(records) == 3305, "direction count")
    totals = defaultdict(Counter)
    stable = defaultdict(Counter)
    check = Funding()
    cases = overlap = 0
    for r in read(ROOT/"locked/roster.csv"):
        t, w, c = int(r["t"]), r["window"], r["clock"]
        marks = old.pop(t) if t in old else new.pop(t)
        overlap += r["kind"] == "both"
        for label in "MF":
            if r["take_"+label] != "True":
                continue
            d = int(r[label])
            item = records.pop((t, label*2))
            demand(item["window"] == w and item["clock"] == c and int(item["d"]) == d, (t,label))
            keys = [(w, c, label*2, tag) for tag in buckets(d)]
            counts = Counter()
            for dt, v in one(marks, d, check):
                for key in keys:
                    totals[key+(dt,)].update(v)
                for k in TESTS:
                    counts[k] += v[k]
                    if dt in (180,360):
                        counts[k+"_end"] += v[k]
                cases += 1
            for key in keys:
                stable[key]["n"] += 1
            for k in TESTS:
                both = counts[k+"_end"] == 2
                flags = {k+"_ends":both, k+"_none":counts[k]==0, k+"_all":counts[k]==181,
                         k+"_unstable":both and counts[k]<181}
                same((t,k), item[k+"_n"], counts[k])
                for col, expected in flags.items():
                    same((t,col), item[col], expected)
                    for key in keys:
                        stable[key][col] += int(expected)
    demand(not old and not new and not records and overlap == 384, "anchor coverage")
    gaps = {(w,c,g,dt) for w,c,method,g,dt in totals}
    n_gap = len(gaps)
    for row in read(scores/"gaps.csv.gz"):
        w,c,g,dt = row["window"], row["clock"], row["group"], int(row["lag"])
        gaps.remove((w,c,g,dt))
        a,b = (totals[w,c,name,g,dt] for name in ("MM","FF"))
        same("n_M", row["n_M"], a["n"])
        same("n_F", row["n_F"], b["n"])
        for k in TESTS:
            delta = Fraction(a[k],a["n"])-Fraction(b[k],b["n"])
            same((w,c,g,dt,k), row[k+"_diff"], float(delta))
        for k in AVERAGES:
            diff = values(a,k)-values(b,k) if a["priced"] and b["priced"] else None
            same((w,c,g,dt,k), row[k+"_diff"], diff)
    n_curve = len(totals)
    for row in read(scores/"curve.csv.gz"):
        key = (row["window"],row["clock"],row["method"],row["group"],int(row["lag"]))
        demand(int(row["wait"]) == key[-1]-60, key)
        item = totals.pop(key)
        for col in row.keys()-{"window","clock","method","group","lag","wait"}:
            same((key,col), row[col], values(item,col))
    for row in read(scores/"stable.csv"):
        key = row["window"],row["clock"],row["method"],row["group"]
        item = stable.pop(key)
        for col in row.keys()-{"window","clock","method","group"}:
            same((key,col),row[col],item[col])
    demand(not stable and not gaps and not totals and cases == 3305*181, "grid")
    output(dict(anchors=2921, common=overlap, calls=3305, tested_scenarios=cases,
                distinct_price_pairs=2921*181, group_rows=n_curve, difference_rows=n_gap,
                mismatches=0), report)


if __name__ == "__main__":
    {"raw":audit_raw, "score":audit_scores}[sys.argv[1]](*map(Path,sys.argv[2:]))
