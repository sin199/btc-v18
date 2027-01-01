"""Audit LC07 from raw bars, first trades and two frozen inputs.

The LC05 candidate grid, labels and augmented least-squares routine follow
the independent LC06 verifier. This script imports no production code.
"""
import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd


def utc(date):
    return pd.Timestamp(date, tz="UTC").value // 1_000_000


MIN = 60_000
WEEK = 7 * 1440 * MIN
EPOCH = utc("2021-12-01")
Q = [utc(f"{year}-{month:02}-01") for year in range(2023, 2027)
     for month in (3, 6, 9, 12) if year > 2023 or month == 12]
N = (Q[-1] - Q[0]) // MIN
START = (Q[0] - EPOCH) // MIN
FIRST = "index_gap/rank-market/first.npz"
HASH = {
    "perp.npy": "4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35",
    "spot.npy": "a87f33dd432a12e550c2739701998c62538a8256a3bc747127d7338b83dd0608",
    FIRST: "c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520",
}
LC05 = "68c295a6bdd7e64565ecd46d2540afc15f4f0da2b3a1934516e3e1fd09059cad"
LC06 = "d21e11a848fe52204aeadbdf6dfe0a7b3075e0e3ab70a4398b0329afcd7c77c0"
CLOCK = "t block H L e".split()
PRIOR = "A D F G U V S".split()
ADD = ["P", "N", "J", "R"]
SCORES = ["p_score", "n_score"]
COLUMNS = CLOCK + PRIOR + ADD + SCORES + ["fallback"]


def digest(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def inputs(bars, arc, report):
    paths = {k: (arc if k == FIRST else bars) / k for k in HASH}
    fingerprints = {k: digest(v) for k, v in paths.items()}
    require(fingerprints == HASH, "source hash mismatch")
    report["inputs_verified"] = len(fingerprints)
    tapes = [np.load(paths[k], mmap_mode="r", allow_pickle=False)
             for k in ("perp.npy", "spot.npy")]
    for tape in tapes:
        require(tape.shape == (START + N, 7) and tape.dtype == np.int64, "bar schema")
    with np.load(paths[FIRST], allow_pickle=False) as z:
        ticks = {k: z[k].astype(np.int64) for k in ("price", "count", "delay", "suspect")}
    require(all(a.shape == (N,) for a in ticks.values()), "first-trade schema")
    return *tapes, ticks


def candidates(perp, spot, report):
    # Each T is the right edge of 13 complete five-minute groups.
    j = np.arange(0, N - 36 + 1, 5)
    stop = START + j[-1]

    def groups(tape):
        return tape[START - 65:stop].reshape(-1, 5, 7)

    def windows(a, width):
        return np.lib.stride_tricks.sliding_window_view(a, width)

    p, s = groups(perp), groups(spot)
    liquid = (p[:, :, 4] > 0).all(1) & (s[:, :, 4] > 0).all(1)
    valid = windows(liquid, 13).all(1)
    h, l = p[:, :, 1].max(1), p[:, :, 2].min(1)
    H, L = windows(h[:-1], 12).max(1), windows(l[:-1], 12).min(1)
    valid &= (h[12:] < H) & (l[12:] > L)
    P = p[12:, -1, 3]
    width = H - L
    gap = np.minimum(H - P, P - L)
    valid &= (width * 10000 >= 20 * P) & (4 * gap <= width)
    valid &= (3 * P <= 10000 * gap) & (10000 * gap <= 25 * P)
    kept = []
    for i in np.flatnonzero(valid):
        if not kept or i - kept[-1] >= 12:
            kept.append(i)
    report["grid"] = len(j)
    report["eligible"] = int(valid.sum())
    report["retained"] = len(kept)
    m = j[kept]
    H, L, P = H[kept], L[kept], P[kept]
    e = np.where(4 * (H - P) <= H - L, 1, -1)
    recent = h[12:][kept] - l[12:][kept]
    features = [10000 * gap[kept] / P, 10000 * (H - L) / P, 10000 * recent / P,
                (2 * P - h[12:][kept] - l[12:][kept]) / np.maximum(recent, 1)]
    end = START + m
    for tape in (perp, spot):
        close = tape[:, 3]
        features.extend(10000 * (close[end - 1] / close[end - 1 - n] - 1)
                        for n in (5, 60))
        # Summing integer quantities directly avoids rolling float roundoff.
        vols = tape[end[:, None] + np.arange(-65, 0), 4:6]
        for n in (5, 60):
            total, buy = vols[:, -n:].sum(1).T
            features.append(2 * buy / total - 1)
        features.append(np.log(12 * vols[:, -5:, 0].sum(1) / vols[:, :-5, 0].sum(1)))
    X = np.column_stack(features).round(6)
    require(X.shape == (len(m), 14) and np.isfinite(X).all(), "feature matrix")
    return m, H, L, P, e, X


def frozen(lc05, lc06, t, H, L, e, report):
    report["lc05_sha256"] = digest(lc05)
    report["lc06_sha256"] = digest(lc06)
    require(report["lc05_sha256"] == LC05, "LC05 digest mismatch")
    require(report["lc06_sha256"] == LC06, "LC06 digest mismatch")
    base = pd.read_csv(lc05, float_precision="round_trip")
    sent = pd.read_csv(lc06, usecols=CLOCK + PRIOR, dtype=np.int64)
    block = np.searchsorted(Q, t, side="right") - 1
    clock = np.column_stack((t, block, H, L, e))
    require(len(base) == 12135 and np.array_equal(clock, base[CLOCK].to_numpy()),
            "LC05 grid mismatch")
    report["clock_verified"] = len(base)
    issued = np.flatnonzero(base["A"].to_numpy() == 1)
    require(len(issued) == 670 and np.array_equal(clock[issued], sent[CLOCK].to_numpy()),
            "LC06 clock mismatch")
    report["lc06_clock_verified"] = len(issued)
    a, b = base[["a", "b"]].to_numpy().T
    require(np.isin(a, [-1, 1]).all(), "invalid prior direction")
    old = np.column_stack((a, b, -e, e))[issued]
    require(np.array_equal(old, sent[["A", "D", "F", "G"]].to_numpy()), "prior directions")
    live = block[issued] >= 6
    idx = issued[live]
    report["warmup"] = int((~live).sum())
    require(len(idx) == 497 and (a[idx] == 1).sum() == 138, "test cohort mismatch")
    raw = base[["ap", "am", "bp", "bm"]].to_numpy(float)
    require(np.isfinite(raw).all(), "invalid prior scores")
    return a, raw, idx, sent.loc[live].reset_index(drop=True)


def designs(tapes, minutes, X, e, prior):
    # Collapse each minute to the integer net buy quantity. For volume
    # weighting the denominator cancels, for trade weighting it does not.
    features = []
    valid = np.ones(len(minutes), dtype=bool)
    before = (START + minutes[:, None]) - np.arange(65, 0, -1)
    for tape in tapes:
        q, b, c = np.moveaxis(tape[before, 4:7], -1, 0)
        good = ((q > 0) & (c > 0)).all(axis=1)
        valid &= good
        volume = q[good]
        count = c[good]
        net = 2 * b[good] - volume

        def total(array, section):
            return array[:, section].sum(axis=1)

        def size(section):
            return total(volume, section) / total(count, section)

        def difference(width):
            section = slice(-width, None)
            by_qty = total(net, section) / total(volume, section)
            by_count = (count[:, section] * (net[:, section] / volume[:, section])).sum(axis=1)
            return by_qty - by_count / total(count, section)

        ratio = size(slice(-5, None)) / size(slice(None, -5))
        add = np.full((len(minutes), 3), np.nan)
        add[good] = np.column_stack((np.log(ratio), difference(5), difference(60)))
        features.append(add.round(6))
    simple = np.column_stack((X, e, prior))
    extended = np.column_stack([simple] + features)
    require(simple.shape[1] == 19 and extended.shape[1] == 25, "design width")
    require(np.isfinite(extended[valid]).all(), "invalid feature")
    return valid, (simple, extended)


def targets(tape, ticks, minutes):
    # Call only on the current training window. Columns are x2, x5, y2, y5.
    indices = minutes[:, None] + [2, 5, 32, 35]
    px = ticks["price"][indices]
    ms = ticks["delay"][indices]
    good = ((px > 0) & (px == tape[indices, 0]) & (tape[indices, 4] > 0)
            & (ticks["count"][indices] > 0) & (ticks["suspect"][indices] == 0)
            & (ms >= 0) & (ms < 10000))
    return good.all(1), np.sign(px[:, 2:] - px[:, :2]).mean(1)


def ridge(train, y, query):
    avg, spread = train.mean(0), train.std(0)
    spread[np.ptp(train, axis=0) == 0] = 1
    # Solve via augmented least squares, without forming the normal equations.
    penalty = np.eye(train.shape[1]) * np.sqrt(0.1 * len(train))
    augmented = np.vstack(((train - avg) / spread, penalty))
    rhs = np.r_[y - y.mean(), np.zeros(train.shape[1])]
    weights = np.linalg.lstsq(augmented, rhs, rcond=None)[0]
    return (y.mean() + ((query - avg) / spread) @ weights).round(10)


def reconstruct(bars, arc, lc05, lc06, report):
    perp, spot, ticks = inputs(bars, arc, report)
    # Archive discrepancies are diagnostic only and never affect row selection.
    report["count_minutes_checked"] = N
    report["count_disagreements"] = int((perp[START:, 6] != ticks["count"]).sum())
    m, H, L, _, e, X = candidates(perp, spot, report)
    eligible = m >= (Q[4] - Q[0]) // MIN
    m = m[eligible]
    t = Q[0] + m * MIN
    e = e[eligible]
    a, raw, idx, alerts = frozen(lc05, lc06, t, H[eligible], L[eligible], e, report)
    valid, matrices = designs((perp, spot), m, X[eligible], e, raw)
    scores = np.full((len(idx), 2), np.nan)
    report["train_by_direction"] = {}
    for k in range(6, 12):
        pool = np.flatnonzero((Q[k - 2] <= t) & (t < Q[k] - WEEK))
        quoted, realized = targets(perp[START:], ticks, m[pool])
        target = -a[pool] * realized
        counts = {}
        for direction in (-1, 1):
            fit = quoted & valid[pool] & (a[pool] == direction)
            counts[str(direction)] = int(fit.sum())
            require(fit.sum() >= 500, "training group too small")
            predict = (valid[idx] & (a[idx] == direction)
                       & (t[idx] >= Q[k]) & (t[idx] < Q[k + 1]))
            for j, matrix in enumerate(matrices):
                scores[predict, j] = ridge(matrix[pool[fit]], target[fit], matrix[idx[predict]])
        report["train_by_direction"][str(k)] = counts
    require(np.isfinite(scores[valid[idx]]).all(), "missing predicted score")
    alerts[SCORES] = scores
    alerts["fallback"] = (~valid[idx]).astype(int)
    report["fallback"] = int(alerts["fallback"].sum())
    old = a[idx]
    p, n = scores.T > 0.10
    alerts["P"] = np.where(p & (old == -1), 1, old)
    alerts["N"] = np.where(n & (old == -1), 1, old)
    alerts["J"] = np.where(n, -old, old)
    alerts["R"] = np.where(n & (old == 1), -1, old)
    return alerts[COLUMNS]


def compare(expected, calls, report):
    report["lc07_sha256"] = digest(calls)
    with calls.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f, strict=True)
        require(next(reader, None) == COLUMNS, "wrong columns")
        rows = list(reader)
    report["rows"] = len(rows)
    require(len(rows) == len(expected), "row count mismatch")
    require(all(len(r) == len(COLUMNS) for r in rows), "field count mismatch")
    got = pd.DataFrame(rows, columns=COLUMNS)
    bad, errors = {}, {}
    for name in COLUMNS:
        ref = expected[name].to_numpy()
        if name in SCORES:
            blank = got[name].eq("").to_numpy()
            require(got.loc[~blank, name].str.fullmatch(r"-?[0-9]+(\.[0-9]{1,10})?").all(),
                    "malformed score")
            values = got[name].mask(blank, np.nan).to_numpy(float)
            require(np.isfinite(values[~blank]).all(), "nonfinite score")
            paired = ~blank & np.isfinite(ref)
            errors[name] = float(np.abs(values[paired] - ref[paired]).max(initial=0))
            mismatch = (blank != np.isnan(ref)) | (paired & (values != ref))
        else:
            require(got[name].str.fullmatch(r"-?[0-9]+").all(), "invalid integer")
            mismatch = got[name].to_numpy(np.int64) != ref
        bad[name] = int(mismatch.sum())
    report["max_abs_error"] = errors
    report["mismatches"] = bad
    require(not any(bad.values()), "LC07 calls mismatch")


def main():
    if len(sys.argv) != 7:
        raise SystemExit("usage: python check_fit.py BARS ARC LC05_CALLS LC06_CALLS LC07_CALLS REPORT_JSON")
    bars, arc, lc05, lc06, calls, dest = map(Path, sys.argv[1:])
    report = {"passed": False}
    try:
        expected = reconstruct(bars, arc, lc05, lc06, report)
        compare(expected, calls, report)
        report["passed"] = True
    finally:
        with dest.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, allow_nan=False)
            f.write("\n")


if __name__ == "__main__":
    main()
