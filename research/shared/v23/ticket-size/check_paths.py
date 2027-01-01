"""Independent LC07 check of the alert clock, paths, costs and wave coverage.

Run with BARS ARC LC06_CALLS LC07_CALLS PATHS_CSV WAVES_CSV REPORT_JSON.
Inherits the LC06 independent replay, using only raw archives and locked calls.
Checks the scoring subset, carried directions and new score-to-side rules.
Training and generation of the two scores are verified separately.
"""
from bisect import bisect_right
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

MIN = 60_000
CUTS = [d.value // 1_000_000 for d in
        pd.date_range("2023-12-01", "2026-12-01", freq="3MS", tz="UTC")]
START, END = CUTS[6], CUTS[-1]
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
MODELS = "ADFGUVSPNJR"
BASE_FIELDS = ["t", "block", "H", "L", "e", *"ADFGUVS"]
LC06 = "d21e11a848fe52204aeadbdf6dfe0a7b3075e0e3ab70a4398b0329afcd7c77c0"
# LC06 blocks 6..11, BASE_FIELDS in file order as integers, comma-separated,
# no header, LF. Includes the seven inherited directions at every test time.
BASELINE = "5462e090c504efe8e3593cee82210888e070d3a654241ab53b008e4111f5ba4f"
PATH_FIELDS = ("t model side lag entry exit entry_ms exit_ms fresh inside ready first "
               "touch actual hit strict use both joint month gross events funding net14 net30").split()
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
    require(len(waves) > 0, "wave count")
    return (tape, price, delay, count, bad, events, fees), waves


def select(lc06_csv, calls_csv, tape):
    require(digest(lc06_csv) == LC06, "sha256 LC06")
    old = pd.read_csv(lc06_csv)
    base = old.loc[old.t.between(START, END, inclusive="left"), BASE_FIELDS]
    require(len(old) == 670 and len(base) == 497, "alert count")
    require(base.A.value_counts().to_dict() == {-1: 359, 1: 138}, "side counts")
    data = base.to_csv(index=False, header=False, lineterminator="\n").encode("ascii")
    require(sha256(data).hexdigest() == BASELINE, "LC06 selection and directions")
    calls = pd.read_csv(calls_csv, keep_default_na=False, dtype={"p_score": str, "n_score": str})
    fields = BASE_FIELDS + list("PNJR")
    require(list(calls.columns) == fields + ["p_score", "n_score", "fallback"], "call fields")
    require(np.isin(calls[["e", *MODELS]], [-1, 1]).all(), "directions")
    q = calls[fields].astype(np.int64)
    require(q.eq(calls[fields]).all().all(), "non-integral calls")
    require(q[BASE_FIELDS].equals(base.reset_index(drop=True)), "inherited calls")
    require(calls.fallback.isin([0, 1]).all(), "fallback")
    for r in calls.itertuples():
        def flip(score):
            if r.fallback:
                require(score == "", ("fallback score", r.t))
                return False
            value = Decimal(score)
            require(value.is_finite() and value == value.quantize(Decimal("1e-10")),
                    ("precision", r.t))
            return value > Decimal("0.10")

        p, n = flip(r.p_score), flip(r.n_score)
        want = (-r.A if p and r.A < 0 else r.A, -r.A if n and r.A < 0 else r.A,
                -r.A if n else r.A, -r.A if n and r.A > 0 else r.A)
        require((r.P, r.N, r.J, r.R) == want, ("score to side", r.t))
    require((q.F == -q.e).all() and (q.G == q.e).all(), "boundary controls")
    require((q.S == np.where((q.U == 1) & (q.V == 1), 1, q.A)).all(), "S direction")
    require((np.diff(q.t) >= 60 * MIN).all(), "cooldown")
    selected = {m: [] for m in MODELS}
    for r in q.itertuples():
        t = r.t
        require(START <= t <= END - 36*MIN and t % (5*MIN) == 0, ("clock", t))
        require(r.block == bisect_right(CUTS, t) - 1, ("block", t))
        k = (t - CUTS[0]) // MIN
        old, last = tape[k-65:k-5], tape[k-5:k]
        h, l, p = int(max(old[:, 1])), int(min(old[:, 2])), int(last[-1, 3])
        w, g = h-l, min(h-p, p-l)
        e = 1 if h-p <= p-l else -1
        require((r.H, r.L, r.e) == (h, l, e), ("range", t))
        require(min(tape[k-65:k, 4]) > 0 and max(last[:, 1]) < h and min(last[:, 2]) > l
                and w*10000 >= 20*p and g*4 <= w and 3*p <= g*10000 <= 25*p, ("setup", t))
        for model in MODELS:
            selected[model].append((t, getattr(r, model), p, h, l))
    return selected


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
    if x and y and not any(bad[i:j]):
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


def recall(alerts, waves):
    result = {s: dict(waves=0, caught=0, late=0, wrong=0, silent=0) for s in (0, 1, -1)}
    for w in waves.itertuples():
        side, receipt = alerts.get(w.touch, (0, 0))
        category = "silent" if not side else "caught" if side == w.side else "wrong"
        for s in (0, w.side):
            result[s]["waves"] += 1
            result[s][category] += 1
            if category == "caught" and receipt > w.anchor:
                result[s]["late"] += 1
    return result


def rebuild(selected, market, waves):
    paths, counts = [], []
    for model, rows in selected.items():
        for lag in (2, 5):
            alerts = {}
            for t, side, p, h, l in rows:
                path = simulate(market, t, side, p, h, l, lag)
                paths.append(dict(model=model, lag=lag, t=t, **path))
                received = t + lag*MIN
                for lead in range(5, 30):
                    alerts[received + lead*MIN] = (side, received)
            for s, tally in recall(alerts, waves).items():
                counts.append(dict(model=model, lag=lag, side=s, **tally))
    frame = pd.DataFrame(paths)
    paired = frame.groupby(["model", "t"])
    frame["both"] = paired.hit.transform("min")
    frame["joint"] = paired.use.transform("min")
    return frame[PATH_FIELDS], pd.DataFrame(counts)[WAVE_FIELDS]


def compare(expected, csv, keys):
    actual = pd.read_csv(csv, keep_default_na=False, float_precision="round_trip")
    require(list(actual.columns) == list(expected.columns), "CSV fields")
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


def main(bars, arc, lc06_csv, calls_csv, paths_csv, waves_csv, report_json):
    market, waves = read_market(bars, arc)
    selected = select(lc06_csv, calls_csv, market[0])
    # Count discrepancies are diagnostics only, never a reason to remove calls.
    mismatches = market[0][:, 6] != market[3]
    start = (START - CUTS[0]) // MIN
    paths, counts = rebuild(selected, market, waves)
    require((len(paths), len(counts)) == (10934, 66), "reconstruction counts")
    errors = compare(paths, paths_csv, ["model", "t", "lag"])
    compare(counts, waves_csv, ["model", "lag", "side"])
    report = dict(verified=True, sources=len(FINGERPRINTS), calls_sha256=digest(calls_csv),
                  lc06_sha256=LC06, baseline_subset_sha256=BASELINE,
                  count_minutes=len(mismatches), count_mismatches=int(mismatches.sum()),
                  test_count_mismatches=int(mismatches[start:].sum()),
                  paths_sha256=digest(paths_csv), waves_sha256=digest(waves_csv),
                  selections={m: len(rows) for m, rows in selected.items()},
                  path_rows=len(paths), wave_rows=len(counts), test_waves=len(waves),
                  missing_pairs=int(paths.gross.isna().sum()), event_count=int(paths.events.sum()),
                  max_absolute_error_bp=errors, tolerance_bp=TOL)
    with report_json.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, sort_keys=True, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
