"""Independent discrete optimization from the published outcome ledger, never using score ranks."""
from collections import Counter, defaultdict
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

ROOT = Path(__file__).resolve().parent
SIDES = (1, -1)
LAGS = (2, 5)


def require(test, name):
    if not test:
        raise RuntimeError(name)


def group_ledger():
    path = "../margin_clock/observations/ledger.csv.gz"
    digest = next(x.split()[0] for x in (ROOT/"INPUTS.sha256").read_text().splitlines()
                  if x.split()[1] == path)
    require(sha256((ROOT/path).read_bytes()).hexdigest() == digest, "ledger changed")
    records = defaultdict(dict)
    with gzip.open(ROOT/path, "rt") as f:
        for r in csv.DictReader(f):
            if int(r["age"]) != 5:
                continue
            t, delay = int(r["d"]), int(r["wait"])
            ident = (r["window"]+"/"+r["arm"], t)
            require(delay in LAGS and delay not in records[ident], "repeated observation")
            clock = t + delay*60_000
            require(int(r["received"]) == clock, "delivery")
            a, b = int(r["price"]), int(r["end"])
            priced = int(r["priced"])
            require(priced == int(min(a, b) > 0), "price status")
            if priced:
                require(0 <= int(r["entry_ms"])-clock < 10_000, "first window")
                require(0 <= int(r["end_ms"])-clock-1_800_000 < 10_000, "second window")
            truth = int(np.sign(b-a)) if priced else 0
            require(truth == int(r["actual"]), "label")
            options = (int(r["X"]), int(r["B"]))
            require(set(options) <= set(SIDES), "expected two signed models in this release")
            records[ident][delay] = (options, truth)
    groups = defaultdict(Counter)
    for (group, _), lagged in records.items():
        require(set(lagged) == set(LAGS) and lagged[2][0] == lagged[5][0], "unmatched lags")
        groups[group][(*lagged[2][0], lagged[2][1], lagged[5][1])] += 1
    return groups


def optimize(freq, mode, target, sided=False):
    # Variables per exchangeable type: number of long and short alerts. Unused = silence.
    # One more variable for the common guaranteed number of hits at the specified volume.
    labels = sorted(freq)
    rows = [(*key, s) for key in labels for s in SIDES]
    dim = len(rows)+1
    k = np.eye(1, dim, dim-1, dtype=np.int64)[0]

    def col(fn):
        return np.array([int(fn(*r)) for r in rows]+[0], dtype=np.int64)

    outside = col(lambda x, b, f, g, s: s not in (x, b))
    quantity = col(lambda *r: True)
    hits = [col(lambda x, b, f, g, s: s == f), col(lambda x, b, f, g, s: s == g)]
    directions = {s: col(lambda x, b, f, g, side: s == side) for s in SIDES}
    total = sum(freq.values())
    upper = np.array([freq[r[:4]] for r in rows]+[target if mode == "hits" else 0], dtype=np.int64)
    if mode != "outside":
        upper[outside == 1] = 0

    constraints = []
    for i, key in enumerate(labels):
        vector = np.zeros(dim, dtype=np.int64)
        vector[2*i:2*i+2] = 1
        constraints.append((vector, 0, freq[key]))
    if mode == "hits":
        require(not sided and total >= target, "invalid target")
        objective = -k
        constraints.append((quantity, target, target))
        for h in hits:
            constraints.append((h-k, 0, total))
    else:
        require(mode in ("keep", "outside"), "unknown objective")
        objective = -quantity if mode == "keep" else outside
        if mode == "outside":
            constraints.append((quantity, target, total))
        for segment in (list(directions.values()) if sided else [quantity]):
            if sided:
                constraints.append((segment, 100, total))
            for h in hits:
                constraints.append(((10*h - 7*quantity)*segment, 0, 3*total))
    matrix, low, high = [np.array(v, dtype=np.int64) for v in zip(*constraints)]
    result = milp(c=objective, integrality=np.ones(dim), bounds=Bounds(np.zeros(dim), upper),
                  constraints=LinearConstraint(matrix, low, high), options={"mip_rel_gap": 0.0})
    if result.status == 2:
        return {"status": "infeasible"}
    require(result.success and result.status == 0 and result.mip_gap < 1e-10, result.message)
    z = np.rint(result.x).astype(np.int64)
    require(np.max(np.abs(z-result.x)) < 1e-6, "fractional choice")
    require(((z >= 0) & (z <= upper)).all(), "bounds")
    values = matrix @ z
    require(((values >= low) & (values <= high)).all(), "integer check failed")
    require(abs(float(result.fun)-int(objective@z)) < 1e-6, "objective check")
    # Only group-level arithmetic witnesses. No signal timestamp or forecast list is exported.
    report = {"status": "optimal", "objective": abs(int(objective@z)),
              "outside": int(outside@z), "kept": int(quantity@z),
              "hits": [int(h@z) for h in hits]}
    if mode == "hits":
        require(report["objective"] == min(report["hits"]), "max-min")
    if sided:
        for side, name in ((1, "long"), (-1, "short")):
            v = directions[side]*z
            n = int(v.sum())
            count = [int(h@v) for h in hits]
            require(n >= 100 and 10*min(count) >= 7*n, "by-side coverage")
            report[name] = dict(kept=n, hits=count, outside=int(outside@v))
    return report


def run():
    groups = group_ledger()
    output = {}
    for name, freq in sorted(groups.items()):
        t = 600 if name.startswith("primary/") else 120
        n = sum(freq.values())
        data = dict(n=n, patterns=len(freq), keep=optimize(freq, "keep", t))
        if n >= t:
            data["hits"] = optimize(freq, "hits", t)
            data["outside"] = optimize(freq, "outside", t)
        if t == 600:
            data["by_side_keep"] = optimize(freq, "keep", t, True)
            data["by_side_outside"] = optimize(freq, "outside", t, True)
        output[name] = data

    # Only now inspect the other calculation.
    proof = json.loads((ROOT/"proof.json").read_text())
    require(output.keys() == proof["groups"].keys(), "scope")
    comparisons = 0
    for name, data in output.items():
        other = proof["groups"][name]
        require(other["n"] == data["n"], "size")
        require(data["keep"]["objective"] == other["single_max_keep"], "max volume")
        comparisons += 1
        if other["missing_slots"]:
            require("hits" not in data, "unattainable requested count")
            continue
        require(data["hits"]["objective"] == other["single_hits"], "max hits")
        require(data["outside"]["objective"] >= other["lower_at_least_target"], "lower bound")
        comparisons += 2
        if "by_side_keep" in data:
            require(data["by_side_keep"]["objective"] <= other["single_max_keep"], "sided max volume")
            require(data["by_side_outside"]["objective"] >= data["outside"]["objective"], "sided minimum")
            comparisons += 2
    return dict(groups=output, checks=comparisons)


if __name__ == "__main__":
    with Path(sys.argv[1]).open("x") as f:
        json.dump(run(), f, indent=2, sort_keys=True)
        f.write("\n")
