"""Second, row-wise implementation. Only reads raw tapes, forecast lock and tables under test."""
from collections import Counter
import csv
from datetime import datetime, timezone
from hashlib import file_digest
import json
import math
from pathlib import Path
import sys

import numpy as np


def need(ok, key):
    if not ok:
        raise ValueError(key)


def records(path):
    with path.open(newline="") as f:
        yield from csv.DictReader(f)


def load(path, sha):
    with path.open("rb") as f:
        need(file_digest(f, "sha256").hexdigest() == sha, path.name)
    return np.load(path, allow_pickle=False, mmap_mode="r")


def tally(t, spot, perp, trades):
    i = (t-1638316800000)//60000-1
    j = (t-1701388800000)//60000
    sign = lambda a, b: int(b > a)-int(b < a)
    path = {}
    for label, tape, delta in (("S60", spot, 60), ("S30", spot, 30), ("C30", perp, 30)):
        path[label] = sign(tape[i, 3], tape[i+delta, 3]) if min(tape[i, 4], tape[i+delta, 4]) > 0 else None

    def quote(m):
        k = j+m
        x = int(trades["price"][k])
        if (x > 0 and trades["count"][k] > 0 and not trades["suspect"][k] and
                0 <= trades["delay"][k] < 10000 and x == perp[i+m+1, 0] and perp[i+m+1, 4] > 0):
            return x

    for label, start, end in (("F0", 0, 30), ("B2", 2, 30), ("B5", 5, 30),
                              ("F2", 2, 32), ("F5", 5, 35)):
        a, b = quote(start), quote(end)
        path[label] = sign(a, b) if a and b else None
    return path


def best_for_each_size(b, f, s, z):
    # For a target h hits per lag, use all useful double hits first.
    # The two residual requirements must be supplied by distinct single hits.
    n = b+f+s+z
    best = {}
    for k in range(1, n+1):
        for h in range(k, -1, -1):
            doubles = min(h, b)
            rest = h-doubles
            if rest <= f and rest <= s and doubles+2*rest <= k:
                best[k] = h
                break
    return best


def match(path, index, expected):
    left = expected.copy()
    for r in records(path):
        key = tuple(r[k] for k in index)
        need(key in left, (path.name, key))
        for name, value in left.pop(key).items():
            ok = r[name] == "" if value is None else math.isclose(float(r[name]), value, abs_tol=1e-12, rel_tol=0)
            need(ok, (path.name, key, name, value, r[name]))
    need(not left, ("missing", path.name))
    return len(expected)


def main(folder, arc, lock, dest, report):
    spot = load(folder/"spot.npy", "a87f33dd432a12e550c2739701998c62538a8256a3bc747127d7338b83dd0608")
    perp = load(folder/"perp.npy", "4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35")
    with load(arc/"index_gap/rank-market/first.npz",
              "c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520") as f:
        trades = {k: f[k] for k in ("price", "delay", "count", "suspect")}
    signals = list(records(lock))
    rows, old, withheld = {}, {}, Counter()
    months = {(f"{2024+(i+11)//12}-{1+(i+11)%12:02d}",): Counter() for i in range(24)}
    counts = Counter()
    steps = {"S60": "", "S30": "S60", "C30": "S30", "F0": "C30", "B2": "F0", "B5": "F0",
             "F2": "B2", "F5": "B5"}
    missing, affected = 0, 0
    suspect = set(np.flatnonzero(perp[-len(trades["price"]):, 6] != trades["count"]))
    suspect = {i for i in suspect if 1701388800000 + int(i)*60000 >= 1733011200000}
    for t in {int(r["t"]) for r in signals}:
        path = tally(t, spot, perp, trades)
        old[t] = path
        for d in (2, 5):
            k = (t-1701388800000)//60000+d
            invalid = path["F"+str(d)] is None
            missing += invalid
            if k in suspect or k+30 in suspect:
                affected += 1
                need(invalid, "suspect used")
    for row in signals:
        pool = row["pool"]
        if pool not in {"H", "K"}:
            continue
        t, p, v = int(row["t"]), int(row["P"]), int(row["V"])
        path = old[t]
        if pool == "K":
            month = datetime.fromtimestamp(t//1000, timezone.utc).strftime("%Y-%m")
            months[month,].update(dict(total=1, long=p == 1, short=p == -1,
                                      ridge_agree=p == int(row["R"]), reversal_agree=p == v))
            counts[path["F2"] == p, path["F5"] == p] += 1
        for side in ("0", str(p)):
            if None in path.values():
                withheld[pool, side] += 1
                continue
            for stage, prev in steps.items():
                r = rows.setdefault((pool, side, stage), Counter())
                a, b = path[stage], path[prev or stage]
                r.update(dict(n=1, hits=a == p, v_hits=a == v, flat=a == 0,
                              fixed=a == p and b != p, spoiled=a != p and b == p,
                              paper_hits=(a > 0) == (p > 0)))
    for (pool, side, stage), r in rows.items():
        r["accuracy"] = r["hits"]/r["n"]
        r["excess"] = (r["hits"]-r["v_hits"])/r["n"]
        r["excluded"] = withheld[pool, side]
        if stage != "S60":
            r["paper_hits"] = None
    for m in months.values():
        for k in ("total", "long", "short", "ridge_agree", "reversal_agree"):
            m[k] += 0
    b, f, s, z = (counts[pair] for pair in ((True, True), (True, False), (False, True), (False, False)))
    best = best_for_each_size(b, f, s, z)
    limit = max([0]+[k for k in best if best[k] >= math.ceil(7*k/10)])
    cap = dict(both=b, fast_only=f, slow_only=s, neither=z, n=sum(counts.values()), keep=480,
               max_min_hits=best[480], max_min_rate=best[480]/480, max_at_70=limit, max_monthly_at_70=limit/24)
    src = dict(paths=2*len(old), mismatched=len(suspect),
               flagged=sum(int(trades["suspect"][k] != 0) for k in suspect),
               endpoints_affected=affected, missing=missing, affected_used=0)
    audit = dict(verified=True, unique_clocks=len(old), sizes_checked=len(best),
                 bridge_rows=match(dest/"bridge.csv", ("pool", "side", "stage"), rows),
                 monthly_rows=match(dest/"months.csv", ("month",), months),
                 capacity=match(dest/"capacity.csv", (), {(): cap}),
                 sources=match(dest/"sources.csv", (), {(): src}))
    with report.open("x") as f:
        json.dump(audit, f, sort_keys=True, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
