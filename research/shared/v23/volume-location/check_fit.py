"""LC06 verification using LC05 independent input and candidate reconstruction."""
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
CLOCK = "t block H L e".split()
DIRECTIONS = "A D F G U V S".split()
SCORES = ["u_score", "v_score"]
COLUMNS = CLOCK + DIRECTIONS + SCORES + ["fallback"]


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


def frozen(calls, t, H, L, e, report):
    report["lc05_sha256"] = digest(calls)
    require(report["lc05_sha256"] == LC05, "LC05 digest mismatch")
    base = pd.read_csv(calls, usecols=CLOCK + ["A", "a", "b"], dtype=np.int64)
    idx = np.flatnonzero(t >= Q[4])
    block = np.searchsorted(Q, t[idx], side="right") - 1
    clock = np.column_stack((t[idx], block, H[idx], L[idx], e[idx]))
    require(np.array_equal(clock, base[CLOCK].to_numpy()), "LC05 clock mismatch")
    report["clock_verified"] = len(idx)
    mask = base["A"].to_numpy() == 1
    alerts = base.loc[mask, CLOCK].reset_index(drop=True)
    require(len(alerts) == 670, "LC05 alert count mismatch")
    alerts["A"], alerts["D"] = base.loc[mask, ["a", "b"]].to_numpy().T
    alerts["F"], alerts["G"] = -e[idx[mask]], e[idx[mask]]
    return idx[mask], alerts


def location(tapes, m, X):
    # Construct equal-weight and incremental volume features in independent batches.
    # Use integer numerators for prices and flows, retaining unrounded means for V.
    common, extra = [], []
    valid = np.ones(len(m), dtype=bool)
    for tape in tapes:
        for width in (60, 240):
            u = np.zeros((len(m), 3))
            delta = np.zeros_like(u)
            for start in range(0, len(m), 512):
                ii = np.arange(start, min(start + 512, len(m)))
                end = START + m[ii]
                h, low, c, q, b = tape[end[:, None] + np.arange(-width, 0), 1:6].T
                ok = (q > 0).all(axis=0)
                valid[ii] &= ok
                if not ok.any():
                    continue
                jj = ii[ok]
                triple = 3 * c[-1, ok]
                dist = triple - (h + low + c)[:, ok]
                sign = np.sign(dist)
                q = q[:, ok]
                imbalance = 2 * b[:, ok] - q
                totals = q.sum(0)
                # q times signed flow cancels the minute denominator.
                u[jj, 0] = (dist * 10000 / triple).mean(0)
                u[jj, 1] = sign.mean(0)
                u[jj, 2] = (sign * imbalance / q).mean(0)
                weighted = np.column_stack((
                    (dist.astype(float) * q).sum(0) * 10000 / triple,
                    (sign * q).sum(0),
                    (sign * imbalance).sum(0),
                )) / totals[:, None]
                delta[jj] = weighted - u[jj]
            common.append(u.round(6))
            extra.append(delta.round(6))
    U = np.column_stack([X] + common)
    V = np.column_stack([U] + extra)
    require(U.shape[1] == 26 and V.shape[1] == 38 and np.isfinite(V).all(), "design")
    return valid, (U, V)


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


def reconstruct(bars, arc, baseline, report):
    perp, spot, ticks = inputs(bars, arc, report)
    m, H, L, _, e, X = candidates(perp, spot, report)
    t = Q[0] + m * MIN
    idx, alerts = frozen(baseline, t, H, L, e, report)
    valid, designs = location((perp, spot), m, X)
    scores = np.full((len(idx), 2), np.nan)
    report["train_by_edge"] = {}
    for k in range(4, 12):
        train = np.flatnonzero((Q[k - 4] <= t) & (t < Q[k] - WEEK))
        quoted, y = targets(perp[START:], ticks, m[train])
        counts = {}
        for edge in (-1, 1):
            use = valid[train] & quoted & (e[train] == edge)
            counts[str(edge)] = int(use.sum())
            require(use.sum() >= 150, "training group too small")
            rows = valid[idx] & (e[idx] == edge) & (alerts["block"].to_numpy() == k)
            for j, design in enumerate(designs):
                scores[rows, j] = ridge(design[train[use]], y[use], design[idx[rows]])
        report["train_by_edge"][str(k)] = counts
    require(np.isfinite(scores[valid[idx]]).all(), "absent fitted scores")
    alerts[SCORES] = scores
    alerts["fallback"] = (~valid[idx]).astype(int)
    report["fallback"] = int(alerts["fallback"].sum())
    for j, name in enumerate(("U", "V")):
        score = scores[:, j]
        alerts[name] = np.select([score > 0, score < 0], [1, -1], alerts["A"])
    switch = (alerts["A"] == -1) & (alerts["U"] == 1) & (alerts["V"] == 1)
    alerts["S"] = np.where(switch, 1, alerts["A"])
    return alerts[COLUMNS]


def compare(expected, calls, report):
    report["lc06_sha256"] = digest(calls)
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
    require(not any(bad.values()), "LC06 calls mismatch")


def main():
    if len(sys.argv) != 6:
        raise SystemExit("usage: python check_fit.py BARS ARC LC05_CALLS LC06_CALLS REPORT_JSON")
    bars, arc, baseline, calls, dest = map(Path, sys.argv[1:])
    report = {"passed": False}
    try:
        expected = reconstruct(bars, arc, baseline, report)
        compare(expected, calls, report)
        report["passed"] = True
    finally:
        with dest.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, allow_nan=False)
            f.write("\n")


if __name__ == "__main__":
    main()
