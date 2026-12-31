"""Independent LC05 reconstruction. No validation or test outcomes are scored."""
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
KEYS = "t block H L e A B a b".split()
SCORES = "ap am bp bm".split()
TOL = 1e-8


def digest(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def inputs(bars, arc, report):
    paths = {k: (arc if k == FIRST else bars) / k for k in HASH}
    report["source_sha256"] = {k: digest(v) for k, v in paths.items()}
    require(report["source_sha256"] == HASH, "source hash mismatch")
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


def labels(tape, ticks, m, H, L, P):
    # m contains only rows from the current fit interval. Tape begins at Q[0].
    def clean(i):
        return (ticks["suspect"][i] == 0) & (tape[i, 4] > 0)

    def quote(i):
        x, ms = ticks["price"][i], ticks["delay"][i]
        ok = clean(i) & (ticks["count"][i] > 0) & (x == tape[i, 0]) & (x > 0)
        return x, ok & (0 <= ms) & (ms < 10000)

    complete = np.ones(len(m), bool)
    Y = np.zeros((len(m), 4))
    for d in (2, 5):
        r = m + d
        x, ok1 = quote(r)
        y, ok2 = quote(r + 30)
        complete &= ok1 & ok2
        before = m[:, None] + np.arange(d)
        hi = np.maximum(tape[before, 1].max(1), x)
        lo = np.minimum(tape[before, 2].min(1), x)
        ready = clean(before).all(1) & (hi < H) & (lo > L)
        ready &= np.maximum(hi - P, P - lo) * 10000 < 20 * P
        path = r[:, None] + np.arange(30)
        up = (tape[path, 1] - x[:, None]) * 10000 >= 20 * x[:, None]
        dn = (x[:, None] - tape[path, 2]) * 10000 >= 20 * x[:, None]
        touch = up | dn
        first = touch.argmax(1)
        confirmed = (first > 5) | ((first == 5) &
                     (ticks["delay"][r + first] >= ticks["delay"][r]))
        can_use = ready & clean(path).all(1) & touch.any(1) & confirmed
        ii = np.arange(len(m)), first
        for k, (hit, same, opposite) in enumerate(((y > x, up, dn), (y < x, dn, up))):
            Y[:, k] += 0.5 * (hit & can_use & same[ii] & ~opposite[ii])
            Y[:, k + 2] += 0.5 * hit
    return complete, Y


def ridge(X, Y, query):
    avg, scale = X.mean(0), X.std(0)
    scale[scale == 0] = 1
    center = Y.mean(0)
    # Solve all four regressions by appending the ridge penalty as extra rows.
    augmented = np.vstack(((X - avg) / scale, np.eye(X.shape[1]) * np.sqrt(len(X) * 0.1)))
    target = np.vstack((Y - center, np.zeros((X.shape[1], Y.shape[1]))))
    coef = np.linalg.lstsq(augmented, target, rcond=None)[0]
    return (((query - avg) / scale) @ coef + center).round(10)


def reconstruct(bars, arc, report):
    perp, spot, ticks = inputs(bars, arc, report)
    m, H, L, P, e, X = candidates(perp, spot, report)
    t = Q[0] + m * MIN
    report["blocks"] = []
    results = []
    for block in range(4, 12):
        train = np.flatnonzero((t >= Q[block - 4]) & (t < Q[block - 1] - WEEK))
        cal = np.flatnonzero((t >= Q[block - 1]) & (t < Q[block] - WEEK))
        test = np.flatnonzero((t >= Q[block]) & (t < Q[block + 1]))
        n = len(cal)
        require(n >= 72, "calibration sample too small")
        complete, Y = labels(perp[START:], ticks, m[train], H[train], L[train], P[train])
        query = np.r_[cal, test]
        scores = np.full((len(query), 4), np.nan)
        stats = {"block": block, "fit_candidates": len(train),
                 "missing_fit_quotes": int((~complete).sum()), "calibration": n, "test": len(test)}
        for side in (-1, 1):
            fit = complete & (e[train] == side)
            stats[f"fit_e{side}"] = int(fit.sum())
            require(fit.sum() >= 150, "insufficient rows per side")
            rows = e[query] == side
            scores[rows] = ridge(X[train[fit]], Y[fit], X[query[rows]])
        require(np.isfinite(scores).all(), "invalid scores")
        out = pd.DataFrame({"t": t[test], "block": block, "H": H[test], "L": L[test], "e": e[test]})
        out[SCORES] = scores[n:]
        for name, pair in zip(("A", "B"), (scores[:, :2], scores[:, 2:])):
            strength = pair.max(1)
            threshold = np.sort(strength[:n])[-72]
            out[name] = (strength[n:] >= threshold).astype(int)
            plus, minus = pair[n:].T
            out[name.lower()] = np.where(plus == minus, -e[test], np.where(plus > minus, 1, -1))
            stats[name] = {"threshold": float(threshold), "selected": int(out[name].sum()),
                           "calibration_selected": int((strength[:n] >= threshold).sum()),
                           "test_ties": int((plus == minus).sum())}
        report["blocks"].append(stats)
        results.append(out[KEYS + SCORES])
    return pd.concat(results, ignore_index=True)


def compare(expected, calls, report):
    report["calls_sha256"] = digest(calls)
    with calls.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f, strict=True)
        header = next(reader, None)
        require(header == KEYS + SCORES, "wrong calls columns")
        rows = list(reader)
    require(all(len(row) == len(header) for row in rows), "wrong field count")
    got = pd.DataFrame(rows, columns=header)
    report["expected_rows"], report["calls_rows"] = len(expected), len(got)
    require(len(got) == len(expected), "row count mismatch")
    require(got.notna().all().all(), "missing CSV fields")
    bad = {}
    for name in KEYS:
        require(got[name].str.fullmatch(r"-?[0-9]+").all(), "invalid integer field")
        bad[name] = int((got[name].to_numpy(np.int64) != expected[name].to_numpy()).sum())
    report["score_tolerance"] = TOL
    report["max_abs_error"] = {}
    for name in SCORES:
        err = np.abs(got[name].to_numpy(float) - expected[name].to_numpy())
        require(np.isfinite(err).all(), "nonfinite scores")
        report["max_abs_error"][name] = float(err.max())
        bad[name] = int((err > TOL).sum())
    report["mismatches"] = bad
    require(not any(bad.values()), "calls mismatch")


def main():
    if len(sys.argv) != 5:
        raise SystemExit("usage: python check_fit.py BARS ARC CALLS_CSV REPORT_JSON")
    bars, arc, calls, dest = map(Path, sys.argv[1:])
    report = {"passed": False}
    try:
        expected = reconstruct(bars, arc, report)
        compare(expected, calls, report)
        report["passed"] = True
    finally:
        with dest.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, allow_nan=False)
            f.write("\n")


if __name__ == "__main__":
    main()
