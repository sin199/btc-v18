"""LC10 post hoc room audit from verified observations and archive delays.

Run with ARC OUT_DIR AUDIT_DIR NEW_REPORT_JSON. No forecasting or selection
code is imported. Integer programs allow any subset within one ready pool.
"""
from collections import Counter, defaultdict
import csv
from hashlib import file_digest
import json
from pathlib import Path
import sys

import numpy as np
from scipy import __version__ as SCIPY
from scipy.optimize import Bounds, LinearConstraint, milp

EPOCH, MIN = 1701388800000, 60_000
FIRST = "index_gap/rank-market/first.npz"
HASH = "c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520"
ARMS = set("AJIBXUFG")
ROOM = ("model n unavailable incomplete no_touch ambiguous too_soon split faded "
        "potential up down realized up_hit down_hit missed fresh_both loose_potential loose_realized").split()
LIMITS = "model ready both fast_only slow_only neither best480 max70".split()
CELLS = LIMITS[2:6]
READ = ("t lag side entry exit entry_ms fresh inside ready first touch actual "
        "hit strict use joint").split()


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def integer_max(cost, bounds, matrix, low, high):
    A, lb, ub = np.array(matrix), np.array(low), np.array(high)
    solve = milp(-np.array(cost), integrality=np.ones(len(cost)),
                 bounds=Bounds(np.zeros(len(cost)), np.array(bounds)),
                 constraints=LinearConstraint(A, lb, ub),
                 options={"mip_rel_gap": 0.0})
    require(solve.success and solve.mip_gap == 0, "no integer optimality certificate")
    x = np.rint(solve.x).astype(np.int64)
    require((x >= 0).all() and (x <= bounds).all() and
            (lb <= A @ x).all() and (A @ x <= ub).all() and
            abs(cost @ x + solve.fun) < 1e-6, "invalid integer witness")
    return int(cost @ x)


def limits(counts):
    # Variables count selected double hits, fast hits, slow hits, misses.
    size = sum(counts)
    max70 = integer_max([1, 1, 1, 1], counts,
                        [[3, 3, -7, -7], [3, -7, 3, -7]], [0, 0], [3*size]*2)
    best = -1
    if size >= 480:
        # Fifth variable lower-bounds the two selected hit totals.
        best = integer_max([0, 0, 0, 0, 1], [*counts, 480],
                           [[1, 1, 1, 1, 0], [1, 1, 0, 0, -1], [1, 0, 1, 0, -1]],
                           [480, 0, 0], [480]*3)
    return best, max70


def read_rows(path, delays):
    data = defaultdict(dict)
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            model = row["model"]
            r = {field: int(row[field]) for field in READ}
            t, d = r["t"], r["lag"]
            i = (t - EPOCH)//MIN + d
            require(model in ARMS and t % (5*MIN) == 0 and d in (2, 5)
                    and 0 <= i < len(delays)-30, ("clock", model, t, d))
            require(int(delays[i]) == r["entry_ms"], ("entry", model, t, d))
            require(-2 <= r["first"] < 30 and r["touch"] in (-1, 0, 1)
                    and r["side"] in (-1, 1), ("sign", model, t))
            r["lead"] = int(r["first"] >= 5 and
                            r["first"]*MIN+int(delays[i+r["first"]])-r["entry_ms"] >= 5*MIN)
            px = r["exit"] - r["entry"]
            actual = (int(px > 0)-int(px < 0)) if min(r["entry"], r["exit"]) > 0 else 0
            require(actual == r["actual"] and r["hit"] == int(r["side"] == actual),
                    ("direction", model, t, d))
            ready = int(r["fresh"] and r["inside"])
            ok = r["lead"] and r["side"] == r["touch"] == actual
            require(r["ready"] == ready and r["strict"] == int(ok and r["fresh"])
                    and r["use"] == int(ok and ready), ("use", model, t, d))
            pair = data[model].setdefault(t, {})
            require(d not in pair, ("duplicate", model, t, d))
            pair[d] = r
    require(set(data) == ARMS, "missing model")
    return data


def reason(rows):
    # Each priority condition is evaluated over both delays before advancing.
    if any(not p["ready"] for p in rows):
        return "unavailable"
    if any(p["exit"] <= 0 or p["first"] == -2 for p in rows):
        return "incomplete"
    if any(p["first"] == -1 for p in rows):
        return "no_touch"
    if any(not p["touch"] for p in rows):
        return "ambiguous"
    if any(not p["lead"] for p in rows):
        return "too_soon"
    if rows[0]["touch"] != rows[1]["touch"]:
        return "split"
    if any(p["actual"] != p["touch"] for p in rows):
        return "faded"
    return "potential"


def derive(model, samples):
    c, b = Counter(n=len(samples)), Counter()
    for t, pair in samples.items():
        require(set(pair) == {2, 5}, ("incomplete pair", model, t))
        a, z = pair[2], pair[5]
        require(a["side"] == z["side"], ("different directions", model, t))
        signs = [s for s in (-1, 1) if all(p["fresh"] and p["lead"]
                 and p["actual"] == p["touch"] == s for p in (a, z))]
        c["fresh_both"] += int(a["fresh"] and z["fresh"])
        c["loose_potential"] += len(signs)
        c["loose_realized"] += int(a["side"] in signs)
        key = reason((a, z))
        c[key] += 1
        require((key == "potential") == bool(signs and a["inside"] and z["inside"]),
                ("inconsistent priority", model, t))
        realized = int(key == "potential" and a["side"] == a["touch"])
        require(realized == a["joint"] == z["joint"], ("joint", model, t))
        if key != "unavailable":
            b[CELLS[3 - 2*a["hit"] - z["hit"]]] += 1
        if key == "potential":
            direction = "up" if a["touch"] == 1 else "down"
            c[direction] += 1
            c[direction + "_hit"] += realized
            c["realized" if realized else "missed"] += 1
    b["ready"] = len(samples)-c["unavailable"]
    require(sum(b[k] for k in CELLS) == b["ready"], ("ready count", model))
    b["best480"], b["max70"] = limits([b[k] for k in CELLS])
    return c, b


def compare(path, expected, fields):
    checked = set()
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        require(reader.fieldnames == fields, ("columns", path.name))
        for row in reader:
            model = row["model"]
            require(model in ARMS and model not in checked and None not in row, ("row", model))
            checked.add(model)
            for k in fields[1:]:
                require(int(row[k]) == expected[model][k],
                        (path.name, model, k, int(row[k]), expected[model][k]))
    require(checked == ARMS, ("incomplete table", path.name))


def main(arc, out, audit, report):
    first = arc/FIRST
    require(digest(first) == HASH, "archive")
    with np.load(first, allow_pickle=False) as src:
        delays = src["delay"]
    data = read_rows(out/"paths.csv", delays)
    rooms, bounds = {}, {}
    for model, pairs in data.items():
        rooms[model], bounds[model] = derive(model, pairs)
    compare(audit/"room.csv", rooms, ROOM)
    compare(audit/"bounds.csv", bounds, LIMITS)
    files = [out/"paths.csv", audit/"room.csv", audit/"bounds.csv"]
    result = dict(verified=True, paired_rows=sum(map(len, data.values())),
                  room_rows=len(rooms), bounds_rows=len(bounds), first_sha256=HASH,
                  scipy=SCIPY, sha256={p.name: digest(p) for p in files},
                  integer_programs=len(bounds)+sum(b["ready"] >= 480 for b in bounds.values()))
    with report.open("x", encoding="utf-8") as f:
        json.dump(result, f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
