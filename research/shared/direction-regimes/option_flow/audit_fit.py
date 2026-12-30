"""Alternately derive features and labels and independently solve the penalized score equations."""
from collections import defaultdict
from hashlib import sha256
from math import fsum, isclose, sqrt
from pathlib import Path
import csv
import gzip
import json
import sys

import numpy as np
from scipy.optimize import root
from scipy.special import expit

from .common import A, BLOCKS, D, DAY, FIRST, HERE, M, Q, ensure, verify, write_json


def rows(file):
    with (gzip.open(file, "rt") if file.suffix == ".gz" else file.open()) as f:
        return list(csv.DictReader(f))


def inputs():
    calls = [r for r in rows(Q/"lock/calls.csv") if FIRST <= int(r["d"]) < D]
    old = {int(r["d"]): int(r["z_Base"]) for r in calls}
    history = defaultdict(list)
    for row in rows(HERE/"source/minutes.csv.gz"):
        item = {k: int(v) for k, v in row.items()}
        history[item["h"]+M].append(item)
    ensure(set(history) == set(old), "input coverage")
    result = {}
    for d, batch in history.items():
        h = d-M
        ensure(sorted(y["start"] for y in batch) == list(range(h-30*M, h, M)), "all intervals")
        z = dict(h=h, d=d, z_base=old[d]*1e-8)
        for lag, suffix in [(15, "_15"), (0, ""), (5, "_5")]:
            high = h-lag*M
            sub = sorted((y for y in batch if high-15*M <= y["start"] < high and y["n"] > 0),
                         key=lambda y: y["first_ms"])
            total = sum(y["n"] for y in sub)
            z["n"+suffix] = total
            z["first"+suffix] = sub[0]["first_ms"] if sub else 0
            z["last"+suffix] = sub[-1]["last_ms"] if sub else 0
            ensure(z["last"+suffix] < high, "feature not available")
            z["index"+suffix] = 0. if total < 2 else 1e4*((sub[-1]["last_index"]-sub[0]["first_index"])
                                                              /sub[0]["first_index"])
            for k in ("put", "call"):
                z[k+"_n"+suffix] = sum(v[k+"_n"] for v in sub)
                den = sqrt(sum(v[k+"_sq"] for v in sub))
                z[k+suffix] = fsum(v[k+"_net"] for v in sub)/den if den else 0.
        result[d] = z
    saved = rows(HERE/"lock/features.csv.gz")
    ensure(len(saved) == len(result) == len({int(x["d"]) for x in saved}), "row count")
    for row in saved:
        z = result[int(row["d"])]
        ensure(row.keys() == z.keys(), "feature columns")
        for k in z:
            if type(z[k]) is int:
                ensure(z[k] == int(row[k]), ("integer feature", k))
            else:
                ensure(isclose(z[k], float(row[k]), abs_tol=2e-12, rel_tol=2e-14), k)
    return calls, result


def solve(x, z, y, reference):
    mean = np.array([fsum(v)/len(v) for v in x.T])
    s = np.array([sqrt(fsum((v-u)**2)/len(v)) for u, v in zip(mean, x.T)])
    s[s == 0.] = 1.
    make = lambda a: np.column_stack((np.ones(len(a)), np.maximum(-4, np.minimum(4, (a-mean)/s))))
    train, test = make(x), make(z)
    errs = [max(np.abs(mean-reference["mean"])), max(np.abs(s-reference["scale"]))]
    probabilities = []
    for head, target in zip(("up", "down"), y.T, strict=True):
        def jacobian_equations(beta):
            residuals = expit(train @ beta)-target
            return np.einsum("ij,i->j", train, residuals)+50*np.r_[0., beta[1:]]
        # Levenberg-Marquardt, finite-difference Jacobian, no use of original fitted weights.
        ans = root(jacobian_equations, np.full(train.shape[1], -0.125), method="lm",
                   options={"ftol": 1e-13, "xtol": 1e-13, "gtol": 1e-13})
        ensure(ans.success and np.max(np.abs(ans.fun)) < 1e-8, ("refit", head))
        errs.append(max(np.abs(ans.x-reference[head])))
        probabilities.append(expit(test @ ans.x))
    return probabilities, float(max(errs))


def labels():
    result = defaultdict(dict)
    for r in rows(Q/"exact/times.csv.gz"):
        t = int(r["d"])
        if t < FIRST or t >= D:
            continue
        k = int(r["minutes"])
        ensure(0 <= int(r["end_ms"])-t-(k+30)*M < 10_000, "observed end")
        sign = int(r["side_exact"])
        ensure(result[t].setdefault(k, sign) == sign, "same-time result")
    return {d: (int(v[2]+v[5] == 2), int(v[2]+v[5] == -2)) for d, v in result.items()}


def run(output):
    verify("ORIGIN", "CAPTURE", "SOURCE", "DATA", "MODEL", "LOCK")
    calls, x = inputs()
    future = labels()
    prior = {(r["clock"], int(r["d"])): r for r in calls if int(r["d"]) >= A}
    rows_out = rows(HERE/"lock/predictions.csv")
    ensure(len(rows_out) == len(prior) == 921, "test selection")
    frozen = {int(z["start"]): z for z in json.loads((HERE/"lock/fits.json").read_text())}
    specs = {
        "Flow": ["z_base", "index", "call", "put"], "Control": ["z_base", "index"],
        "Stale": ["z_base", "index_5", "call_5", "put_5"],
        "Prior": ["z_base", "index_15", "call_15", "put_15"]}
    summaries = []
    for a, b in zip(BLOCKS, BLOCKS[1:]):
        fit = frozen[a]
        times = sorted(u for u in x if u <= a-1476*M)
        dates = sorted(u for u in x if a <= u < b)
        ids = np.array([(t, *future[t]) for t in times], dtype="<i8")
        y = ids[:, 1:]
        ensure(fit["training"] == len(times) and fit["testing"] == len(dates) and
               fit["positives"] == y.sum(axis=0).tolist() and
               fit["train_sha256"] == sha256(ids.tobytes()).hexdigest() and
               fit["last_d"] == max(times) and max(times)+36*M <= a-DAY and
               fit["gap_minutes"] == (a-max(times))//M-36 and fit["stop"] == b, "temporal isolation")
        rebuilt = {t: {} for t in dates}
        error = 0.
        max_quant = 0
        for method, names in specs.items():
            target = fit["models"][method]
            ensure(names == target["fields"], "inputs")
            array = lambda ticks: np.array([[x[t][k] for k in names] for t in ticks])
            (up, dn), err = solve(array(times), array(dates), y, target)
            error = max(error, err)
            for d, p, q in zip(dates, up, dn, strict=True):
                z = round((p-q)*1e8)
                rebuilt[d].update({method: int(np.sign(z if z else x[d]["z_base"])),
                                   "z_"+method: z, "up_"+method: round(p*1e8), "down_"+method: round(q*1e8)})
        ensure(error < 1e-8, ("weights", a, error))
        n = 0
        for decision in rows_out:
            d = int(decision["d"])
            if not a <= d < b:
                continue
            old = prior.pop((decision["clock"], d))
            ensure(all(old[k] == decision[k] for k in decision.keys() & old.keys()), "baseline lock")
            data = rebuilt[d].copy()
            c, p = x[d]["call"], x[d]["put"]
            direct = int(np.sign(c+p))
            data.update(WithOption=direct or int(old["Base"]), FadeOption=-direct or int(old["Base"]),
                        Agree=data["Flow"] if np.sign(c) == np.sign(p) == data["Flow"] else 0)
            for key, value in data.items():
                diff = abs(int(decision[key])-value)
                if key.startswith(("z_", "up_", "down_")):
                    max_quant = max(max_quant, diff)
                    ensure(diff <= 1, ("rounded score", d, key, diff))
                else:
                    ensure(not diff, ("sign", d, key))
            n += 1
        summaries.append(dict(start=a, rows=n, unique=len(dates), trained=len(times), gap=fit["gap_minutes"],
                              max_parameter_error=error, max_score_units=max_quant))
    ensure(not prior, "missing prediction")
    result = dict(source_times=len(x), records=len(rows_out), snapshots=summaries, binary_fits=24,
                  new_signs=7*len(rows_out), disagreements=0)
    write_json(output, result)
    print(result)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
