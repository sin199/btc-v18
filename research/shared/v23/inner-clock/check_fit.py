"""Independent LC10 interior-clock reconstruction using the LC09 audit method.
Use only cooled candidates. Fit via augmented least squares and integer score ranks.
"""
import csv
from decimal import Decimal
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
LC10 = "t block H L e j b x u jp jm bp bm xp xm up um I".split()
SCORES = "jp jm bp bm xp xm up um".split()
UNIT = 10**10
BUDGET = 72
HOUR = 60 * MIN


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


def cooldown(times, eligible):
    """Take the earliest available candidate, then jump past its open hour."""
    pool = np.flatnonzero(eligible)
    times_in_pool = times[pool]
    result = np.zeros(len(times), dtype=bool)
    i = 0
    while i < len(pool):
        result[pool[i]] = True
        i = times_in_pool.searchsorted(times_in_pool[i] + HOUR)
    return result


def opposed(tape, end):
    # No q*r multiplication. BTC spot units and price ticks can overflow a product.
    window = tape[end[:, None] + np.arange(-30, 0)]
    volume, bought = window[:, :, 4], window[:, :, 5]
    require(((0 <= bought) & (bought <= volume) & (volume > 0)).all(), "volume window")
    q = bought - (volume - bought)
    open_, close = window[:, :, 0], window[:, :, 3]
    mask = ((q > 0) & (close < open_)) | ((q < 0) & (close > open_))
    net = np.where(mask, q, 0)
    return [net[:, -n:].sum(1) / volume[:, -n:].sum(1) for n in (5, 30)]


def interior(width, gap, price):
    return ((width * 10000 >= 20 * price) & (4 * gap > width) &
            (10 * price <= 10000 * gap) & (10000 * gap <= 50 * price))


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
    valid &= interior(width, gap, P)
    raw = np.flatnonzero(valid)
    m = j[raw]
    K = cooldown(m * MIN, np.ones(len(m), bool))
    report["grid"] = len(j)
    report["eligible"] = len(raw)
    report["retained"] = int(K.sum())
    raw = raw[K]
    m = m[K]
    require((np.diff(m) >= 60).all(), "cooldown violation")
    H, L, P = H[raw], L[raw], P[raw]
    e = np.where(2 * P > H + L, 1, -1)
    recent = h[12:][raw] - l[12:][raw]
    features = [10000 * gap[raw] / P, 10000 * (H - L) / P, 10000 * recent / P,
                (2 * P - h[12:][raw] - l[12:][raw]) / np.maximum(recent, 1)]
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
    for tape in (perp, spot):
        features.extend(opposed(tape, end))
    X = np.column_stack(features).round(6)
    require(X.shape == (len(m), 18) and np.isfinite(X).all(), "feature matrix")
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
    direction = np.zeros((len(m), 2))
    buffered = np.ones((len(m), 2), dtype=bool)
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
        can_use = ready & clean(path).all(1) & touch.any(1) & (first >= 6)
        ii = np.arange(len(m)), first
        for k, (hit, same, opposite) in enumerate(((y > x, up, dn), (y < x, dn, up))):
            direction[:, k] += 0.5 * hit
            buffered[:, k] &= hit & can_use & same[ii] & ~opposite[ii]
    require((buffered <= (direction == 1)).all(), "misaligned targets")
    return complete, np.column_stack((buffered, direction))


def ridge(X, Y, query):
    avg, scale = X.mean(0), X.std(0)
    scale[scale == 0] = 1
    center = Y.mean(0)
    # Solve four regressions per feature group by appending the ridge penalty as extra rows.
    augmented = np.vstack(((X - avg) / scale, np.eye(X.shape[1]) * np.sqrt(len(X) * 0.1)))
    target = np.vstack((Y - center, np.zeros((X.shape[1], Y.shape[1]))))
    coef = np.linalg.lstsq(augmented, target, rcond=None)[0]
    return (((query - avg) / scale) @ coef + center).round(10)


def schedule(scores, n):
    """Order the rounded base j scores as integer units, including ties."""
    require(n >= BUDGET and n < len(scores), "calibration size")
    rounded = np.rint(scores * UNIT).astype(np.int64)
    require(np.array_equal(rounded / UNIT, scores), "unrounded prediction")
    values = rounded[:, :2].max(1)
    cutoff = np.partition(values[:n], n - BUDGET)[n - BUDGET]
    passing = values >= cutoff
    require(np.count_nonzero(values[:n] > cutoff) < BUDGET <= passing[:n].sum(), "rank")
    return int(cutoff) / UNIT, int(passing[:n].sum()), passing[n:]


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
        require(len(train) and n >= BUDGET and len(test), "empty fold")
        require(t[train[-1]] + 36 * MIN < t[cal[0]], "immature labels")
        require(t[cal[-1]] + WEEK < t[test[0]], "calibration embargo")
        complete, Y = labels(perp[START:], ticks, m[train], H[train], L[train], P[train])
        query = np.r_[cal, test]
        scores = np.full((len(query), len(SCORES)), np.nan)
        stats = {"block": block, "fit_candidates": len(train),
                 "missing_fit_quotes": int((~complete).sum()), "calibration": n, "test": len(test),
                 "calibration_first": int(t[cal[0]]), "calibration_last": int(t[cal[-1]])}
        for side in (-1, 1):
            fit = complete & (e[train] == side)
            require(fit.sum() >= 150, "insufficient rows per side")
            selected = train[fit]
            stats[f"fit_e{side}"] = dict(n=len(selected), first=int(t[selected[0]]),
                                         last=int(t[selected[-1]]),
                                         missing=int((~complete & (e[train] == side)).sum()),
                                         sums=dict(zip(SCORES[:4], Y[fit].sum(0).tolist())))
            rows = e[query] == side
            scores[rows, :4] = ridge(X[selected, :14], Y[fit], X[query[rows], :14])
            extra = ridge(X[selected], Y[fit], X[query[rows]])
            # x predicts b and u predicts j.
            scores[rows, 4:] = extra[:, [2, 3, 0, 1]]
        require(np.isfinite(scores).all(), "invalid scores")
        out = pd.DataFrame({"t": t[test], "block": block, "H": H[test],
                            "L": L[test], "e": e[test]})
        out[SCORES] = scores[n:]
        for i, name in enumerate("jbxu"):
            plus, minus = scores[n:, 2*i:2*i + 2].T
            out[name] = np.where(plus == minus, -e[test], np.where(plus > minus, 1, -1))
            stats[name + "_test_ties"] = int((plus == minus).sum())
        cutoff, sent, flags = schedule(scores, n)
        out["I"] = flags.astype(int)
        stats["I"] = dict(cutoff=cutoff, calibration_sent=sent, test_sent=int(flags.sum()))
        report["blocks"].append(stats)
        results.append(out)

    all_test = pd.concat(results, ignore_index=True)
    require((np.diff(all_test.t.to_numpy()) >= HOUR).all(), "overlap")
    report["test_sent"] = int(all_test.I.sum())
    return all_test


def compare(expected, calls, columns, report):
    with calls.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f, strict=True)
        require(next(reader, None) == columns, "wrong calls columns")
        rows = list(reader)
    report["expected_rows"], report["calls_rows"] = len(expected), len(rows)
    require(len(rows) == len(expected), "row count mismatch")
    require(all(len(row) == len(columns) for row in rows), "wrong field count")
    got = pd.DataFrame(rows, columns=columns)
    bad = report["mismatches"] = {}
    for name in columns:
        if name in SCORES:
            # Decimal accepts trailing zeroes but does not hide extra precision.
            actual = [Decimal(x) for x in got[name]]
            require(all(x.is_finite() for x in actual), "nonfinite score")
            predicted = (Decimal(f"{x:.10f}") for x in expected[name])
            bad[name] = sum(x != y for x, y in zip(actual, predicted))
        else:
            require(got[name].str.fullmatch(r"-?[0-9]+").all(), "invalid integer field")
            bad[name] = int((got[name].to_numpy(np.int64) != expected[name].to_numpy()).sum())
    return not any(bad.values())


def main():
    if len(sys.argv) != 5:
        raise SystemExit("usage: python -B check_fit.py BARS ARC CALLS_CSV NEW_REPORT_JSON")
    bars, arc, calls, dest = map(Path, sys.argv[1:])
    report = {"passed": False, "model": "LC10"}
    try:
        report["calls_sha256"] = digest(calls)
        expected = reconstruct(bars, arc, report)
        require(compare(expected, calls, LC10, report), "calls mismatch")
        report["passed"] = True
    finally:
        with dest.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, allow_nan=False)
            f.write("\n")


if __name__ == "__main__":
    main()
