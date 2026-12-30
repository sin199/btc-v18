"""Lock OF01 predictions. No access to any current-block target in the fitting or feature functions."""
from collections import defaultdict
from hashlib import sha256
from itertools import groupby
from math import sqrt
from pathlib import Path
import csv
import gzip
import sys

import numpy as np
from scipy.special import expit

from margin_clock.model import estimate, score, standardize
from .common import A, C, D, M, DAY, FIRST, BLOCKS, Q, ensure, slots, verify, write_json, write_rows

ORIGINAL = ("Base", "First", "Close", "WithP", "AgainstP", "WithQ", "AgainstQ",
            "Fade15", "Fade60", "Long", "Short")
OFFSETS = {"": 0, "_5": 5, "_15": 15}
SPECS = {"Control": ("z_base", "index"),
         "Flow": ("z_base", "index", "call", "put"),
         "Stale": ("z_base", "index_5", "call_5", "put_5"),
         "Prior": ("z_base", "index_15", "call_15", "put_15")}
RULES = ("Flow", "Control", "Stale", "Prior", "WithOption", "FadeOption", *ORIGINAL)
PREDICTIONS = (*RULES, "Agree")


def roster():
    with (Q/"lock/calls.csv").open() as file:
        rows = [{k: v if k in ("month", "clock", "window") else int(v) for k, v in x.items()}
                for x in csv.DictReader(file) if FIRST <= int(x["d"]) < D]
    ensure(all(r["clock"] in ("P", "Q") and r["d"] == r["h"]+M for r in rows), "P,Q")
    ensure(len(rows) == len({(r["d"], r["clock"]) for r in rows}), "one decision per calendar")
    rows.sort(key=lambda x: (x["h"], x["clock"]))
    for _, g in groupby(rows, lambda x: x["d"]):
        ensure(len(set((r["z_Base"], r["Base"]) for r in g)) == 1, "same-time prior direction")
    return rows


def features_at(h, bins):
    starts = list(range(h-30*M, h, M))
    ensure([v["start"] for v in bins] == starts and all(v["h"] == h for v in bins), "input clock")
    out = {"h": h, "d": h+M}
    for b in bins:
        for side in ("call", "put"):
            count, sq, net = (b[side+s] for s in ("_n", "_sq", "_net"))
            ensure(count >= 0 and net*net <= count*sq and (sq > 0) == (count > 0), "flow bounds")
        if b["n"]:
            ensure(b["start"] <= b["first_ms"] <= b["last_ms"] < b["start"]+M and
                   min(b["first_index"], b["last_index"]) > 0, "event-time boundary")
    for name, offset in OFFSETS.items():
        half = bins[15-offset:30-offset]
        good = [b for b in half if b["n"] > 0]
        head = good[0]["first_index"] if good else 0
        tail = good[-1]["last_index"] if good else 0
        out["n"+name] = sum(b["n"] for b in half)
        out["first"+name] = good[0]["first_ms"] if good else 0
        out["last"+name] = good[-1]["last_ms"] if good else 0
        out["index"+name] = 10000*(tail-head)/head if out["n"+name] >= 2 else 0.
        for kind in ("call", "put"):
            net = sum(b[kind+"_net"] for b in half)
            sq = sum(b[kind+"_sq"] for b in half)
            out[kind+"_n"+name] = sum(b[kind+"_n"] for b in half)
            out[kind+name] = net/sqrt(sq) if sq else 0.
    return out


def features(source):
    old = {x["h"]: x["z_Base"] for x in roster()}
    with gzip.open(source/"minutes.csv.gz", "rt") as stream:
        numbers = ({k: int(v) for k, v in r.items()} for r in csv.DictReader(stream))
        matrix = [features_at(h, list(batch)) for h, batch in groupby(numbers, lambda v: v["h"])]
    ensure([row["h"] for row in matrix] == slots(), "all source windows")
    for row in matrix:
        row["z_base"] = old[row["h"]]/1e8
    return matrix


def mature(stream, start):
    """Never parse current or future outcomes. A full day's embargo follows the latest possible label."""
    by_time = defaultdict(dict)
    for row in stream:
        d = int(row["d"])
        if d < FIRST or d+36*M > start-DAY:
            continue
        lag, side = int(row["minutes"]), int(row["side_exact"])
        ensure(lag in (2, 5) and side in (-1, 0, 1), "training direction")
        ensure(int(row["entry_ms"]) >= d+lag*M and int(row["end_ms"]) < d+36*M, "training prices")
        ensure(by_time[d].setdefault(lag, side) == side, "overlap label")
    ensure(all(set(t) == {2, 5} for t in by_time.values()), "both training clocks")
    return {d: (int(v[2] == v[5] == 1), int(v[2] == v[5] == -1)) for d, v in by_time.items()}


def model_block(matrix, labels, start, stop):
    train = [x for x in matrix if FIRST <= x["d"] and x["d"]+36*M <= start-DAY]
    test = [x for x in matrix if start <= x["d"] < stop]
    ensure(train and test and set(labels) == {x["d"] for x in train}, "strict training membership")
    stamp = np.asarray([(x["d"], *labels[x["d"]]) for x in train], dtype="<i8")
    y = stamp[:, 1:].astype(float)
    info = dict(start=start, stop=stop, training=len(train), testing=len(test), last_d=train[-1]["d"],
                gap_minutes=(start-train[-1]["d"])//M-36, train_sha256=sha256(stamp.tobytes()).hexdigest(),
                positives=stamp[:, 1:].sum(axis=0).tolist(), models={})
    packed = {x["d"]: {"block": start} for x in test}
    for name, fields in SPECS.items():
        def X(samples):
            return np.asarray([[x[k] for k in fields] for x in samples], dtype=float)
        fit = estimate(X(train), y)
        info["models"][name] = {"fields": list(fields), **fit}
        xx = X(test)
        a = standardize(xx, np.array(fit["mean"]), np.array(fit["scale"]))
        up, down = [np.rint(expit(a @ fit[h])*1e8).astype(np.int64) for h in ("up", "down")]
        strength = score(xx, fit)
        for row, u, v, z in zip(test, up, down, strength, strict=True):
            out = packed[row["d"]]
            out["up_"+name] = int(u)
            out["down_"+name] = int(v)
            out["z_"+name] = int(z)
            out[name] = int(np.sign(z) or np.sign(row["z_base"]))
    for x in test:
        out = packed[x["d"]]
        simple = int(np.sign(x["call"]+x["put"]))
        old = int(np.sign(x["z_base"]))
        out["WithOption"], out["FadeOption"] = simple or old, -simple or old
        out["Agree"] = out["Flow"] if x["call"]*out["Flow"] > 0 and x["put"]*out["Flow"] > 0 else 0
    return packed, info


def run(source, output):
    verify("ORIGIN", "CAPTURE", "SOURCE", "MODEL", "DATA")
    matrix = features(source)
    forecasts, fits = {}, []
    for start, stop in zip(BLOCKS[:-1], BLOCKS[1:], strict=True):
        with gzip.open(Q/"exact/times.csv.gz", "rt") as stream:
            history = mature(csv.DictReader(stream), start)
        predicted, block = model_block(matrix, history, start, stop)
        ensure(not set(predicted) & forecasts.keys(), "overlapping test blocks")
        forecasts.update(predicted)
        fits.append(block)
    calls = []
    for r in roster():
        d = r["d"]
        if d >= A:
            v = forecasts[d]
            ensure(v["block"] == r["block"] and r["window"] == ("primary" if d < C else "recent"),
                   "prior fit boundary")
            calls.append({k: r[k] for k in ("h", "d", "clock", "month", "window", "z_Base", *ORIGINAL)} | v)
    ensure(len(calls) == 921 and all(set(PREDICTIONS) <= r.keys() for r in calls), "frozen size")
    output.mkdir()
    write_rows(output/"features.csv.gz", matrix)
    write_rows(output/"predictions.csv", calls)
    write_json(output/"fits.json", fits)
    print([(x["training"], x["testing"], x["gap_minutes"]) for x in fits], len(calls))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
