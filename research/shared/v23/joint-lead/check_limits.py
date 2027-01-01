"""Independent LC09 oracle checks using integer linear optimization over eight cells.

python -B check_limits.py OUT_DIR AUDIT_DIR NEW_REPORT_JSON
Input is paired path evidence. No individual selection is returned or stored.
"""
import csv
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import sys

import numpy as np
import scipy
from scipy.optimize import Bounds, LinearConstraint, milp


MODELS = tuple("APJMO")
CELLS = tuple(product((0, 1), repeat=3))  # fast hit, slow hit, at least one unready
LIMITS = "model pool n both fast_only slow_only neither best480 max70 perfect_add".split()
STALE = ["model", "min_unready"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def records(path, columns, exact=False):
    with path.open("r", encoding="utf-8", newline="") as fp:
        rows = csv.DictReader(fp)
        fields = rows.fieldnames or []
        require(len(fields) == len(set(fields)), "duplicate headers")
        require(fields == columns if exact else set(columns) <= set(fields),
                "wrong fields in " + path.name)
        for row in rows:
            require(None not in row and None not in row.values(), "malformed row")
            yield row


def observed(path):
    """Keep the same t in both clocks. Readiness may differ across the clocks."""
    keys = ["model", "lag", "t", "ready", "hit"]
    pending = {model: {} for model in MODELS}
    for row in records(path, keys):
        arm = row["model"]
        if arm not in MODELS:
            continue
        lag, tick = int(row["lag"]), int(row["t"])
        hit, ready = int(row["hit"]), int(row["ready"])
        require(lag in (2, 5) and hit in (0, 1) and ready in (0, 1), "invalid flags")
        pair = pending[arm].setdefault(tick, {})
        require(lag not in pair, "duplicate observation")
        pair[lag] = hit, ready
    result = {}
    for arm, rows in pending.items():
        require(rows and all(len(x) == 2 for x in rows.values()), "missing pair " + arm)
        count = dict.fromkeys(CELLS, 0)
        for pair in rows.values():
            (fast, r2), (slow, r5) = pair[2], pair[5]
            count[fast, slow, 1 - r2 * r5] += 1
        result[arm] = np.array([count[c] for c in CELLS], dtype=int)
    return result


def solve(count, problem, target=480):
    """Eight existing-cell counts, new perfect items and guaranteed hit count."""
    # All constants and constraint coefficients are integers. Require the solver
    # to close the gap and verify its integer witness after rounding.
    basis = np.array(CELLS).T
    add, floor = np.eye(10, dtype=int)[8:]
    fast = np.r_[basis[0], 1, 0]
    slow = np.r_[basis[1], 1, 0]
    unready = np.r_[basis[2], 0, 0]
    size = np.r_[np.ones(9, dtype=int), 0]
    ub = np.r_[count, target if problem == "perfect_add" else 0,
               target if problem == "best480" else 0]
    rows = []
    if problem != "max70":
        rows.extend([(size, target), (-size, -target)])
    for hit in (fast, slow):
        margin = hit - floor if problem == "best480" else 10 * hit - 7 * size
        rows.append((margin, 0))
    cost = {"best480": -floor, "max70": -size, "perfect_add": add,
            "min_unready": unready}[problem]
    a, b = (np.asarray(column) for column in zip(*rows))
    res = milp(c=cost, integrality=np.ones(10, dtype=int), bounds=Bounds(0, ub),
               constraints=LinearConstraint(a, b, np.inf), options={"mip_rel_gap": 0})
    if res.status == 2:
        require(problem == "min_unready" or (problem == "best480" and sum(count) < target),
                "unexpected infeasibility " + problem)
        return -1
    require(res.success and res.status == 0 and res.mip_gap < 1e-8, "unclosed " + problem)
    x = np.rint(res.x).astype(int)
    require(np.max(np.abs(x - res.x)) < 1e-6 and (x >= 0).all() and (x <= ub).all()
            and (a @ x >= b).all(), "invalid witness " + problem)
    require(abs(cost @ x - res.fun) < 1e-6, "objective mismatch " + problem)
    return abs(int(cost @ x))


def tables(by_arm):
    limits, stale = {}, {}
    for arm, full in by_arm.items():
        for pool in ("all", "ready"):
            count = full.copy()
            if pool == "ready":
                count[np.array(CELLS)[:, 2] == 1] = 0
            categories = count.reshape(4, 2).sum(axis=1)
            limits[arm, pool] = (int(count.sum()), *map(int, categories[::-1]),
                                 *(solve(count, key) for key in LIMITS[-3:]))
        stale[arm,] = (solve(full, "min_unready"),)
    return limits, stale


def compare(path, fields, nkeys, expected):
    checked = set()
    for row in records(path, fields, exact=True):
        key = tuple(row[k] for k in fields[:nkeys])
        require(key not in checked and key in expected, "unexpected or repeated key " + str(key))
        checked.add(key)
        for field, value in zip(fields[nkeys:], expected[key], strict=True):
            require(int(row[field]) == value, f"{key} {field}: expected {value}, got {row[field]}")
    require(checked == set(expected), "missing keys in " + path.name)


def main(out, audit, report):
    files = out / "paths.csv", audit / "limits.csv", audit / "stale.csv"
    limits, stale = tables(observed(files[0]))
    compare(files[1], LIMITS, 2, limits)
    compare(files[2], STALE, 1, stale)
    result = dict(verified=True, method="integer programs over eight paired cells",
                  scipy=scipy.__version__, target=480, required_per_delay=336,
                  limits_rows=len(limits), stale_rows=len(stale),
                  integer_programs=3 * len(limits) + len(stale),
                  sha256={p.name: sha256(p.read_bytes()).hexdigest() for p in files})
    with report.open("x", encoding="utf-8") as fp:
        json.dump(result, fp, indent=2, sort_keys=True)
        fp.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
