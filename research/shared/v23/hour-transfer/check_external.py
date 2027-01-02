"""Independent post-lock audit of archived hourly scores, K and published metrics.

python -B check_external.py BARS PAPER SOURCE OUT REPORT_JSON
PAPER is the upstream results directory. No training or external code is run.
"""
from bisect import bisect_left, insort
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
from math import isclose
from pathlib import Path
import sys

import duckdb
import numpy as np
from sklearn.metrics import accuracy_score, log_loss, roc_auc_score


def midnight(year, month):
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp()) * 1000


HOUR = 3_600_000
START, END = midnight(2024, 12), midnight(2026, 12)
ORIGIN = midnight(2021, 12)
WIDTH, RANK = 90 * 24, 65
MODELS = {"ET": "Extra_trees", "L2": "Logit_L2_ridge"}
AHEAD = {"h1": 1, "h4": 4, "FX": 24, "expand": 24}
FIELDS = "pool t hour O P R Q D E L V".split()


def need(ok, where):
    if not ok:
        raise ValueError(where)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def records(path, fields):
    with path.open(newline="", encoding="utf-8") as f:
        rows = csv.DictReader(f)
        need(rows.fieldnames == fields if isinstance(fields, list)
             else fields <= set(rows.fieldnames), "fields: "+path.name)
        for r in rows:
            need(None not in r and None not in r.values(), "ragged: "+path.name)
            yield r


def old_clock(path, flag, side, expected):
    result = {}
    for r in records(path, {"t", flag, side}):
        need(r[flag] in ("0", "1"), "old flag")
        if r[flag] == "1":
            t, value = int(r["t"]), int(r[side])
            need(t not in result and START <= t < END and t % 300000 == 0
                 and abs(value) == 1, "old clock")
            result[t] = value
    need(len(result) == expected, "old coverage")
    return result


def gate(history, hours, width=WIDTH, rank=RANK):
    # Order-statistic window contains the previous width observations only.
    def strength(t):
        return abs(history[t] - 0.5)
    ordered = sorted(strength(hours[0]-i*HOUR) for i in range(1, width+1))
    selected = set()
    for t in hours:
        if strength(t) >= ordered[-rank]:
            selected.add(t)
        expired = strength(t-width*HOUR)
        need(ordered.pop(bisect_left(ordered, expired)) == expired, "window")
        insort(ordered, strength(t))
    return selected


def verify_clock(spot, probs, src, out):
    j = old_clock(src/"lc09_calls.csv", "J", "j", 711)
    x = old_clock(src/"lc10_calls.csv", "I", "x", 716)
    need(j.keys().isdisjoint(x), "clocks")
    hours = range(START, END, HOUR)
    need(len(hours) == 17520, "hour coverage")
    primary = probs["h1", "ET"]
    high = gate(primary, hours)
    hourly = {}
    for h in hours:
        idx = (h-ORIGIN)//60000-1
        close, prior = spot[idx, 3], spot[idx-60, 3]
        need(min(close, prior) > 0, "spot close")
        hourly[h] = 1 if close < prior else -1
    clocks = {"J": j, "X": x, "H": hourly, "K": {h: hourly[h] for h in high}}
    keys = {(name, t) for name, clock in clocks.items() for t in clock}
    source = {"P": ("h1", "ET"), "R": ("h1", "L2"), "Q": ("h4", "ET"),
              "D": ("FX", "ET"), "E": ("expand", "ET"), "L": ("h1", "ET")}
    for r in records(out/"locked.csv", FIELDS):
        pool, t = r["pool"], int(r["t"])
        need((pool, t) in keys, f"duplicate or extra {pool} {t}")
        keys.remove((pool, t))
        h = t-t%HOUR
        expected = {"hour": h, "O": clocks[pool][t], "V": hourly[h]}
        for code, data in source.items():
            expected[code] = 1 if probs[data][h-HOUR*(code == "L")] > .5 else -1
        for code, value in expected.items():
            need(int(r[code]) == value, f"mismatch {pool} {t} {code}")
    need(not keys, f"missing {len(keys)}")
    return {key: len(v) for key, v in clocks.items()}


def metric(y, p, fold):
    p = p.astype(np.float64)  # Input scores include float32. Evaluate log-loss in double precision.
    scores = [roc_auc_score(y[fold == f], p[fold == f]) for f in np.unique(fold)]
    return dict(n=len(y), auc=roc_auc_score(y, p), mean_auc=np.mean(scores),
                above=sum(s > .5 for s in scores), accuracy=accuracy_score(y, p > .5),
                up=y.mean(), logloss=log_loss(y, np.clip(p, 1e-12, 1-1e-12)))


def verify_metrics(db, files, probs, spot, out):
    common = set.intersection(*(set(d) for d in probs.values()))
    expected, audited = {}, {}
    max_error = 0.
    for key, path in files.items():
        period, model = key
        rows = db.execute("select epoch_ms(timestamp_utc), y, p, fold, fwd_ret "
                          "from read_parquet(?) order by timestamp_utc", [str(path)]).fetchnumpy()
        t, y, p, fold, ret = rows.values()
        need(set(y) == {0, 1} and np.isfinite(ret).all() and
             (y == (ret > 0)).all(), "invalid paper label")
        need(set(fold) == set(range(16)), "quarters")
        for k in range(16):
            a = midnight(2023+k//4, 1+3*(k%4))
            b = midnight(2023+(k+1)//4, 1+3*((k+1)%4))
            need(((t[fold == k] >= a) & (t[fold == k] < b)).all(), "fold date")
        n = AHEAD[period]
        ok = (t >= START) & (t+n*HOUR <= END)
        idx = (t[ok]-ORIGIN)//60000-1
        reconstructed = spot[idx+n*60, 3]/spot[idx, 3]-1
        need(np.array_equal(y[ok], reconstructed > 0), "spot label mismatch")
        need(np.allclose(ret[ok], reconstructed, rtol=0, atol=1e-12), "spot return mismatch")
        audited[period+"_"+model] = len(idx)
        expected["all", period, model] = metric(y, p, fold)
        keep = np.isin(t, list(common))
        expected["common", period, model] = metric(y[keep], p[keep], fold[keep])
    fields = "sample period model n auc mean_auc above accuracy up logloss".split()
    for r in records(out/"paper.csv", fields):
        key = (r["sample"], r["period"], r["model"])
        need(key in expected, f"unexpected row {key}")
        for column, value in expected.pop(key).items():
            got = float(r[column])
            need(isclose(got, value, rel_tol=0, abs_tol=1e-10),
                 f"{key} {column} expected {value} observed {got}")
            max_error = max(max_error, abs(got-value))
    need(not expected, "missing paper rows")
    return dict(common_hours=len(common), metric_rows=16, max_error=round(max_error, 13),
                spot_label_checks=audited)


def main(bars, paper, src, out, report):
    hashes = {}
    for path, expected in (
            (bars/"spot.npy", "a87f33dd432a12e550c2739701998c62538a8256a3bc747127d7338b83dd0608"),
            (src/"lc09_calls.csv", "5521053d73410c4d3b6ff8b38fe77b8a072ad3bb98e058f2be4bb7500519d516"),
            (src/"lc10_calls.csv", "102d85f47e72a5009f1e6a966d0c720f1403111a3bb1fa5128a2827a93cfe34d")):
        hashes[path.name] = digest(path)
        need(hashes[path.name] == expected, "wrong source "+path.name)
    spot = np.load(bars/"spot.npy", mmap_mode="r", allow_pickle=False)
    files, probs = {}, {}
    db = duckdb.connect(config={"threads": 1})
    for period in AHEAD:
        for model, name in MODELS.items():
            path = paper/("oos_"+period)/(name+"_pred.parquet")
            hashes[path.relative_to(paper).as_posix()] = digest(path)
            files[period, model] = path
            rows = db.execute("select epoch_ms(timestamp_utc), p from read_parquet(?)",
                              [str(path)]).fetchall()
            need(all(t % HOUR == 0 and 0 <= p <= 1 for t, p in rows), "score range")
            probs[period, model] = dict(rows)
            need(len(dict(rows)) == len(rows), "duplicate hour")
    clocks = verify_clock(spot, probs, src, out)
    summary = verify_metrics(db, files, probs, spot, out)
    db.close()
    for name in ("locked.csv", "paper.csv"):
        hashes[name] = digest(out/name)
    with report.open("x") as f:
        json.dump(dict(verified=True, pools=clocks, sha256=hashes, **summary),
                  f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
