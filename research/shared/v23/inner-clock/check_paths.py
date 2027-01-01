"""Independent LC10 replay of sends, delivery paths, costs and wave coverage.

Run with BARS ARC LC09_CALLS_CSV OUT_DIR NEW_REPORT_JSON. The candidate grid, scores
and calibration thresholds undergo a separate fit audit.
No labels, path values or wave outcomes are taken from the scoring code.
"""
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import file_digest
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

MIN = 60_000
CUTS = [d.value // 1_000_000 for d in
        pd.date_range("2023-12-01", "2026-12-01", freq="3MS", tz="UTC")]
START, END = CUTS[4], CUTS[-1]
BAR_START = 1638316800000
TAPE_OFFSET = (CUTS[0] - BAR_START) // MIN
PERP = "perp.npy"
TRADES = "index_gap/rank-market/first.npz"
RATES = "onset_clock/settlements.csv"
HISTORY = "premium/market/waves.csv.gz"
FINGERPRINTS = {
    PERP: "4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35",
    TRADES: "c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520",
    RATES: "dd04e9310ef431e6487224628ad6ba4d8fa902b47357dae689378abd0935c25b",
    HISTORY: "1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d",
}
LC09_SHA256 = "5521053d73410c4d3b6ff8b38fe77b8a072ad3bb98e058f2be4bb7500519d516"
# Row key -> (send clock, side head, sign). Two independent schedules.
OUTER = {"A": ("A", "a", 1), "J": ("J", "j", 1)}
INNER = {
    "I": ("I", "j", 1),
    "B": ("I", "b", 1),
    "X": ("I", "x", 1),
    "U": ("I", "u", 1),
    "F": ("I", "e", -1),
    "G": ("I", "e", 1),
}
LAGS = (2, 5)
OLD_FIELDS = "t block H L e a b p j ap am bp bm pp pm jp jm A P J M".split()
CALL_FIELDS = "t block H L e j b x u jp jm bp bm xp xm up um I".split()
DUAL_FIELDS = "model side waves nominal priced joint".split()
PATH_FIELDS = ("t model side lag entry exit entry_ms exit_ms fresh inside ready first "
               "touch actual hit strict use both joint buffer month gross events funding net14 net30").split()
WAVE_FIELDS = "model lag side waves caught late wrong silent".split()
BP = ["gross", "funding", "net14", "net30"]
TOL = 1e-8


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def read_market(bars, arc):
    src = {k: (bars if k == PERP else arc) / k for k in FINGERPRINTS}
    for k, path in src.items():
        require(digest(path) == FINGERPRINTS[k], "sha256 " + k)
    tape = np.load(src[PERP], allow_pickle=False, mmap_mode="r")[TAPE_OFFSET:]
    n = (END - CUTS[0]) // MIN
    require(tape.shape == (n, 7) and tape.dtype == np.int64, PERP)
    with np.load(src[TRADES], allow_pickle=False) as f:
        price, delay, count, flag = [f[k] for k in ("price", "delay", "count", "suspect")]
    require(all(a.shape == (n,) for a in (price, delay, count, flag)), TRADES)
    bad = (flag != 0) | (tape[:, 4] <= 0)
    rates = pd.read_csv(src[RATES], dtype={"rate": str, "mark": str})
    events = rates.event_ms.tolist()
    require(all(i < j for i, j in zip(events, events[1:])), RATES)
    fees = [Decimal(r.rate) * Decimal(r.mark) for r in rates.itertuples()]
    waves = pd.read_csv(src[HISTORY])
    waves = waves[(waves.touch >= START) & (waves.touch < END)]
    require(waves.side.isin([-1, 1]).all() and (waves.touch % MIN == 0).all(), HISTORY)
    require(len(waves) == 10314 and (np.diff(waves.touch) > 0).all(), "wave grid")
    return (tape, price, delay, count, bad, events, fees), waves


def select(calls_csv, tape, inner):
    arms = INNER if inner else OUTER
    heads = "jbxu" if inner else "abpj"
    indicators = "I" if inner else "APJM"
    columns = CALL_FIELDS if inner else OLD_FIELDS
    scores = [head+d for head in heads for d in "pm"]
    calls = pd.read_csv(calls_csv, keep_default_na=False, dtype={s: str for s in scores})
    require(list(calls.columns) == columns and isinstance(calls.index, pd.RangeIndex),
            "call fields")
    integers = calls.drop(columns=scores)
    require(integers.astype(np.int64).eq(integers).all().all(), "non-integral calls")
    require(np.isin(calls[list("e"+heads)], [-1, 1]).all(), "directions")
    require(np.isin(calls[list(indicators)], [0, 1]).all(), "indicators")
    require((np.diff(calls.t) >= 60*MIN).all(), "candidate cooldown")
    if inner:
        require(calls.I.sum() > 0, "no interior calls")
    else:
        require(len(calls) == 12135 and calls.A.sum() == 670 and calls.J.sum() == 711,
                "baseline counts")
    selected = {m: [] for m in arms}
    for r in calls.itertuples():
        t = int(r.t)
        require(START <= t <= END - 36*MIN and t % (5*MIN) == 0, ("clock", t))
        require(r.block == bisect_right(CUTS, t) - 1, ("block", t))
        k = (t - CUTS[0]) // MIN
        old, last = tape[k-65:k-5], tape[k-5:k]
        h, l, p = int(max(old[:, 1])), int(min(old[:, 2])), int(last[-1, 3])
        w, g = h-l, min(h-p, p-l)
        e = 1 if h-p < p-l else -1
        require((r.H, r.L, r.e) == (h, l, e), ("range", t))
        require(min(tape[k-65:k, 4]) > 0 and max(last[:, 1]) < h and min(last[:, 2]) > l
                and w*10000 >= 20*p, ("setup", t))
        if inner:
            require(g*4 > w and 10*p <= g*10000 <= 50*p, ("wrong interior zone", t))
        else:
            require(g*4 <= w and 3*p <= g*10000 <= 25*p, ("wrong exterior zone", t))
        for head in heads:
            pos, neg = (Decimal(getattr(r, head + d)) for d in "pm")
            require(all(x.is_finite() and x == x.quantize(Decimal("1e-10"))
                        for x in (pos, neg)), ("precision", head, t))
            predicted = -e if pos == neg else 1 if pos > neg else -1
            require(getattr(r, head) == predicted, ("direction", head, t))
        for model, (clock, head, sign) in arms.items():
            if getattr(r, clock):
                selected[model].append((t, sign*getattr(r, head), p, h, l))
    return selected, set(calls.t)


def simulate(market, t, side, p, h, l, lag):
    tape, price, delay, count, bad, events, fees = market
    k = (t - CUTS[0]) // MIN
    i, j = k + lag, k + lag + 30

    def quote(u):
        x = int(price[u])
        if bad[u] or count[u] <= 0 or not 0 <= delay[u] < 10_000 or x != tape[u, 0]:
            return 0
        return x if x > 0 else 0

    x, y = quote(i), quote(j)
    dx, dy = int(delay[i]), int(delay[j])
    actual = int(y > x) - int(y < x) if x and y else 0
    hit = side == actual
    lo = min(x, int(min(tape[k:i, 2])))
    hi = max(x, int(max(tape[k:i, 1])))
    clean = x > 0 and not any(bad[k:i])
    fresh = clean and 500 * max(hi-p, p-lo) < p
    inside = clean and l < lo and hi < h
    first, touch, strict = -2, 0, False
    if x and not any(bad[i:j]):
        first = -1
        distance = (x + 499) // 500
        for u in range(i, j):
            up = int(tape[u, 1]) >= x + distance
            down = int(tape[u, 2]) <= x - distance
            if up or down:
                early_enough = u-i > 5 or (u-i == 5 and int(delay[u]) >= dx)
                first, touch = u-i, int(up) - int(down)
                strict = fresh and hit and early_enough and touch == side
                break
    nevents = 0
    pnl = [None] * 4
    if x and y:
        start = bisect_right(events, t + lag*MIN + dx)
        stop = bisect_right(events, t + (lag+30)*MIN + dy)
        nevents = stop - start
        gross = Decimal(10_000*side*(y-x)) / x
        cost = sum(fees[start:stop], Decimal(0)) * (1_000_000*side) / x
        pnl = [float(z) for z in (gross, cost, gross-cost-14, gross-cost-30)]
    return dict(side=side, entry=x, exit=y, entry_ms=dx, exit_ms=dy, hit=int(hit),
                fresh=int(fresh), inside=int(inside), ready=int(fresh and inside),
                first=first, touch=touch, actual=actual,
                month=datetime.fromtimestamp(t // 1000, timezone.utc).strftime("%Y-%m"),
                strict=int(strict), use=int(strict and inside), events=nevents,
                **dict(zip(BP, pnl)))


def recall(rows, pairs, waves):
    # Each matching interval is 24 minutes wide. The 60-minute cooldown
    # implies at most one compatible send per wave and delay.
    sends = [r[0] for r in rows]
    counts = {(lag, side): dict(waves=0, caught=0, late=0, wrong=0, silent=0)
              for lag in LAGS for side in (0, 1, -1)}
    dual = {side: dict(waves=0, nominal=0, priced=0, joint=0) for side in (0, 1, -1)}
    for w in waves.itertuples():
        lo, hi = w.touch - 29*MIN, w.touch - 5*MIN
        timely = []
        for lag in LAGS:
            i = bisect_left(sends, lo - lag*MIN)
            if i == len(sends) or sends[i] + lag*MIN > hi:
                status = "silent"
            elif rows[i][1] != w.side:
                status = "wrong"
            elif sends[i] + lag*MIN > w.anchor:
                status = "late"
            else:
                status = "early"
                timely.append(sends[i])
            for side in (0, w.side):
                group = counts[lag, side]
                group["waves"] += 1
                group["caught" if status in ("early", "late") else status] += 1
                group["late"] += int(status == "late")
        for side in (0, w.side):
            dual[side]["waves"] += 1
        if len(timely) != 2 or timely[0] != timely[1]:
            continue
        t = timely[0]
        pair = pairs[t]
        priced = all(path["entry"] > 0 and
                     lo <= t + lag*MIN + path["entry_ms"] <= min(w.anchor, hi)
                     for lag, path in pair.items())
        for side in (0, w.side):
            dual[side]["nominal"] += 1
            dual[side]["priced"] += int(priced)
            dual[side]["joint"] += int(priced and all(path["use"] for path in pair.values()))
    return counts, dual


def rebuild(selected, market, waves):
    paths, counts, dual = [], [], []
    for model, rows in selected.items():
        pairs = {}
        for t, side, p, h, l in rows:
            pair = {lag: simulate(market, t, side, p, h, l, lag) for lag in LAGS}
            pairs[t] = pair
            both = all(z["hit"] for z in pair.values())
            joint = all(z["use"] for z in pair.values())
            buffer = joint and all(z["first"] >= 6 for z in pair.values())
            for lag, path in pair.items():
                paths.append(dict(model=model, lag=lag, t=t, **path,
                                  both=int(both), joint=int(joint), buffer=int(buffer)))
        by_delay, simultaneous = recall(rows, pairs, waves)
        for (lag, side), tally in by_delay.items():
            counts.append(dict(model=model, lag=lag, side=side, **tally))
        for side, tally in simultaneous.items():
            dual.append(dict(model=model, side=side, **tally))
    return (pd.DataFrame(paths)[PATH_FIELDS], pd.DataFrame(counts)[WAVE_FIELDS],
            pd.DataFrame(dual)[DUAL_FIELDS])


def compare(expected, csv, keys):
    actual = pd.read_csv(csv, keep_default_na=False, float_precision="round_trip")
    require(sorted(actual.columns) == sorted(expected.columns) and
            isinstance(actual.index, pd.RangeIndex), (csv.name, "CSV fields"))
    require(len(expected) == len(actual), ("rows", len(expected), len(actual)))
    exp = expected.set_index(keys, verify_integrity=True).sort_index()
    got = actual.set_index(keys, verify_integrity=True).sort_index()
    require(exp.index.equals(got.index), ("keys", list(exp.index.symmetric_difference(got.index)[:3])))
    errors = {}
    for col in exp:
        if col in BP:
            blank = got[col].eq("")
            require(blank.equals(exp[col].isna()), ("missing", col))
            v = got.loc[~blank, col].astype(float)
            diff = (v - exp.loc[~blank, col].astype(float)).abs()
            ok = diff.le(TOL)
            errors[col] = float(diff.max()) if len(diff) else 0.0
        else:
            ok = got[col].eq(exp[col])
        if not ok.all():
            key = ok.index[~ok][0]
            raise ValueError((col, key, "expected", exp.at[key, col], "received", got.at[key, col]))
    return errors


def main(bars, arc, lc09, out_dir, report_json):
    require(digest(lc09) == LC09_SHA256, "LC09 clock")
    calls_csv, paths_csv = out_dir / "calls.csv", out_dir / "paths.csv"
    waves_csv, dual_csv = out_dir / "waves.csv", out_dir / "dual.csv"
    market, waves = read_market(bars, arc)
    old, outer_times = select(lc09, market[0], False)
    new, inner_times = select(calls_csv, market[0], True)
    require(outer_times.isdisjoint(inner_times), "outer and inner candidate overlap")
    selected = {**old, **new}
    # Count discrepancies are diagnostics only, never a reason to remove calls.
    mismatches = market[0][:, 6] != market[3]
    start = (START - CUTS[0]) // MIN
    paths, counts, dual = rebuild(selected, market, waves)
    errors = compare(paths, paths_csv, ["model", "t", "lag"])
    compare(counts, waves_csv, ["model", "lag", "side"])
    compare(dual, dual_csv, ["model", "side"])
    report = dict(verified=True, sources=len(FINGERPRINTS), calls_sha256=digest(calls_csv),
                  lc09_sha256=LC09_SHA256, inner_candidates=len(inner_times),
                  outer_candidates=len(outer_times), shared_candidates=0,
                  count_minutes=len(mismatches), count_mismatches=int(mismatches.sum()),
                  test_count_mismatches=int(mismatches[start:].sum()),
                  paths_sha256=digest(paths_csv), waves_sha256=digest(waves_csv),
                  dual_sha256=digest(dual_csv), dual_rows=len(dual),
                  selections={m: len(rows) for m, rows in selected.items()},
                  path_rows=len(paths), wave_rows=len(counts), test_waves=len(waves),
                  missing_pairs=int(paths.gross.isna().sum()), event_count=int(paths.events.sum()),
                  max_absolute_error_bp=errors, tolerance_bp=TOL)
    with report_json.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, sort_keys=True, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
