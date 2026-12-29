"""Independent exhaustive dense clock audit. No call to path, grade, expiry or bundle."""
from collections import Counter
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from .schedule import HERE, ROOT, verify, check
from .audit_source import restore

CLOCK = np.arange(120000, 300001, dtype=np.int32)


def dense(events):
    # Populate the next observed trade timestamp backwards. No search at change points.
    events = events.astype(np.int32)
    index = np.full(190000, len(events), np.int32)
    index[events[:, 0]-120000] = np.arange(len(events), dtype=np.int32)
    np.minimum.accumulate(index[::-1], out=index[::-1])
    quotes = np.vstack((events, np.array([[310000, 0]], dtype=np.int32)))[index[:180001]]
    quotes[quotes[:, 0]-CLOCK >= 10000] = 0
    return quotes[:, 0], quotes[:, 1]


def causal(history, price, side):
    valid = history[history[:, 0] < 285000]
    check(len(valid) and price > 0 and abs(side) == 1, "missing history")
    # Upwards and downwards differ only in which extremum is adverse.
    px = valid[:, 1 if side > 0 else 2]
    cutoff = (px-price)*1000*side >= price
    first = (valid[cutoff, 0].min()+15000) if cutoff.any() else 300000
    return (CLOCK > valid[0, 0]+15000) & (CLOCK <= first)


def seconds(t, a, x, b, y, ref, highs, lows):
    # Direct slicing of individual independent second windows.
    got = []
    hi, lo = highs.astype(np.int64), lows.astype(np.int64)
    pre = np.where(((hi-ref)*500 >= ref) | ((lo != 0) & ((ref-lo)*500 >= ref)))[0]
    for i, second in enumerate(range(120, 301)):
        j = i*1000
        stop = second+1800
        k, px, u, end = (int(z[j]) for z in (a, x, b, y))
        before = int(pre[0]) if len(pre) and pre[0] < second else -1
        side = 0
        at = -1
        if px:
            low = lo[second:stop]
            up = np.flatnonzero((hi[second:stop]-px)*500 >= px)
            down = np.flatnonzero((low > 0) & ((px-low)*500 >= px))
            if len(up) or len(down):
                first = int(up[0]) if len(up) else 1800
                last = int(down[0]) if len(down) else 1800
                at = min(first, last)
                side = int(first < last)-int(last < first)
        got.append((t+k if k else 0, px, t+u+1800000 if u else 0, end, before, at, side))
    return np.asarray(got)


def detail(s, x, y, go, alt):
    live = (x > 0) & (y > 0)
    diff = (y-x)*s
    hit = (diff > 0) & live
    mis = int(np.argmin(hit))
    when, why = -1, "na"
    if hit[0] and hit[-1] and not hit[mis]:
        when = int(CLOCK[mis])
        bad = (int(s*(y[0]-x[mis]) <= 0), int(s*(y[mis]-x[0]) <= 0))
        why = (("neither", "end"), ("entry", "both"))[bad[0]][bad[1]] if live[mis] else "unpriced"
    state = np.sign(y-x).astype(np.int8)*live
    flips = (hit[:-1] != hit[1:]).sum()
    changes = (state[:-1] != state[1:]).sum()
    ok_count, sec_count = int(hit.sum()), int(hit[::1000].sum())
    stats = dict(first_correct=hit[0], last_correct=hit[-1], both=hit[0] and hit[-1],
                 neither=not hit[0] and not hit[-1], right_ms=ok_count, flat_ms=(live & (diff == 0)).sum(),
                 unpriced_ms=(~live).sum(), right_seconds=sec_count, always=ok_count == 180001, never=ok_count == 0,
                 all_seconds=sec_count == 181, no_seconds=sec_count == 0, caught_late=when != -1,
                 missed_mid=not hit[0] and not hit[-1] and ok_count > 0, first_failure=when, flips=flips,
                 side_changes=changes, same_direction=not changes and bool(state[0]), issued_ms=go.sum(),
                 kept_right_ms=hit[go].sum(), reverse_ms=alt.sum(), reverse_right_ms=hit[alt].sum())
    return hit, stats, why


def common_check(sweep, totals, details, counts):
    with np.load(sweep/"common.npz", allow_pickle=False) as z:
        check(np.array_equal(z["counts"], totals) and tuple(z["windows"]) == ("primary", "recent")
              and tuple(z["calendars"]) == ("Wait", "Swap") and tuple(z["policies"]) == ("X", "Guard")
              and tuple(z["sides"]) == ("long", "short") and tuple(z["metrics"]) == ("issued", "right")
              and tuple(z["lag_range"]) == (120000, 300000), "all clocks and sides")
    counts["integer_cells_verified"] = totals.size
    delays = pd.read_csv(sweep/"delays.csv")
    stability = pd.read_csv(sweep/"stability.csv")
    check(len(delays) == 24 and len(stability) == 12, "group counts")
    for row in delays.itertuples():
        grid = totals[int(row.window == "recent"), int(row.calendar == "Swap"), int(row.policy == "Guard")]
        n, right = grid.sum(axis=0) if row.side == "all" else grid[int(row.side == "short")]
        check(n.min() == row.n_min and n.max() == row.n_max and (n == 0).sum() == row.empty_ms and
              right.min() == row.right_min and right.max() == row.right_max, "clock range")
        np.testing.assert_allclose([row.mean_issued, row.mean_right, row.weighted],
                                   [n.mean(), right.mean(), right.sum()/n.sum()], atol=1e-12, rtol=0)
        for kind, scale in (("worst", 1), ("best", -1)):
            pos = int(getattr(row, kind+"_ms")-120000)
            den, num = int(n[pos]), int(right[pos])
            check(getattr(row, kind+"_issued") == den and getattr(row, kind+"_right") == num
                  and abs(getattr(row, kind)-num/den) < 1e-12, "extreme clock")
            # Establish the extremum with cross products, not rounded ratios.
            check(((right.astype(np.int64)*den-n.astype(np.int64)*num)*scale >= 0).all(), "ordering")
        if row.window == "primary" and row.side == "all":
            mask = (n >= 600) & (right*10 >= n*7)
            for i in (0, 1):
                mask &= (grid[i, 0] >= 100) & (10*grid[i, 1] >= 7*grid[i, 0])
            check(mask.sum() == row.pass_ms, "support")
    for row in stability.itertuples():
        group = details[(details.window == row.window) & (details[row.calendar] == 1)]
        if row.side != "all":
            group = group[group.X == (1 if row.side == "long" else -1)]
        check(len(group) == row.n and sum(group.all_seconds*~group.always.astype(bool)) == row.seconds_missed_failure
              and sum(group.no_seconds*~group.never.astype(bool)) == row.seconds_missed_success, "per-row inclusions")
        for field in stability.columns[4:]:
            if field.startswith("cause_"):
                check((group.cause == field[6:]).sum() == getattr(row, field), field)
            elif field in group:
                check(group[field].sum() == getattr(row, field), field)


def original_p(times, arr, stats):
    previous = pd.read_csv(ROOT/"index_gap/seconds-market/paths.csv.gz")
    prev = previous.set_index(["t", "lag"], verify_integrity=True)
    idx = pd.MultiIndex.from_product([times-60000, np.arange(180, 361)])
    v = prev.loc[idx].reset_index()
    fields = ["entry_ms", "entry", "end_ms", "end", "hit_sec", "first_side"]
    check(np.array_equal(arr[:, :, [0, 1, 2, 3, 5, 6]].reshape(-1, 6), v[fields].values), "earlier second study")
    # pre_sec starts one minute earlier there and has a different reference price.
    fx = pd.read_csv(ROOT/"onset_clock/settlements.csv")
    times, amount = fx.event_ms.to_numpy(), (fx.rate*fx.mark*100).to_numpy()
    idx = np.searchsorted(times, v.end_ms, side="right")-1
    charged = (idx >= 0) & (times[idx] > v.entry_ms) & v.entry.gt(0) & v.end.gt(0)
    check(np.array_equal(charged, v.charged), "P payments")
    check(np.array_equal(v.priced, v.entry.gt(0) & v.end.gt(0)), "P availability")
    base = v.entry.where(v.priced == 1)
    gross = 10000*(v.end-base)/base
    fee = 10000*np.where(charged, amount[idx], 0)/base
    turns = (base+v.end)/base
    for label, s in (("long", 1), ("short", -1)):
        expect = dict(gross=s*gross, funding=s*fee, net=s*(gross-fee)-7*turns, stress=s*(gross-fee)-15*turns)
        for name, values in expect.items():
            np.testing.assert_allclose(values, v[label+"_"+name], rtol=0, atol=1e-9, equal_nan=True)
    stats["prior_P_second_paths"] = len(v)
    stats["prior_P_payments"] = int(charged.sum())


def run(sweep, dest):
    verify("PINS", "LOCK", "SOURCE", "BEFORE", "MARKET", "RULES", "METHOD")
    details = pd.read_csv(sweep/"paths.csv", keep_default_na=False)
    calls = pd.read_csv(HERE/"expiry.csv")
    pd.testing.assert_frame_equal(calls, details[list(calls.columns)], check_exact=True)
    with np.load(HERE/"market/before.npz", allow_pickle=False) as f:
        history = restore(f, "pre", ("ms", "high", "low"))
        anchor = f["anchor"]
        check(np.array_equal(f["d"], calls.d), "prefix dates")
    with np.load(HERE/"market/after.npz", allow_pickle=False) as f:
        entry, end = [restore(f, name, ("ms", "price")) for name in ("entry", "end")]
        hi, lo = f["high"], f["low"]
        check(np.array_equal(f["d"], calls.d), "outcome dates")
    with np.load(sweep/"seconds.npz", allow_pickle=False) as f:
        check(np.array_equal(f["d"], calls.d) and np.array_equal(f["lag_s"], np.arange(120, 301)), "integer lags")
        values = f["values"]
    total = np.zeros((2, 2, 2, 2, 2, 180001), dtype=np.int32)
    stats = Counter()
    for i, rec in enumerate(details.itertuples()):
        a, x = dense(entry[i])
        b, y = dense(end[i])
        check((rec.anchor_ms-rec.d, rec.anchor) == tuple(anchor[i]), "anchor")
        go = causal(history[i], rec.anchor, rec.X)
        alt = causal(history[i], rec.anchor, -rec.X)
        check(np.array_equal(go, (rec.available <= CLOCK) & (CLOCK < rec.expires))
              and np.array_equal(alt, (rec.available <= CLOCK) & (CLOCK < rec.reverse_expires)), "prefix gates")
        np.testing.assert_array_equal(seconds(rec.d, a, x, b, y, rec.anchor, hi[i], lo[i]), values[i])
        passed, numbers, why = detail(rec.X, x, y, go, alt)
        for k, number in numbers.items():
            check(int(number) == getattr(rec, k), (rec.d, k))
        check(why == rec.cause, "first miss")
        for j, use in enumerate((rec.Wait, rec.Swap)):
            if use:
                g = total[int(rec.window == "recent"), j, :, int(rec.X < 0)]
                g[0, 0] += 1
                g[0, 1] += passed
                g[1, 0] += go
                g[1, 1] += passed & go
        stats["slots"] += 1
        stats["clock_pairs"] += len(x)
        stats["integer_pairs"] += len(x[::1000])
        stats["unpriced_pairs"] += int(numbers["unpriced_ms"])
        stats["flat_pairs"] += int(numbers["flat_ms"])
    check(stats["slots"] == len(values) == len(history) == len(entry) == len(end) == len(hi), "length")
    common_check(sweep, total, details, stats)
    mask = calls.arm.eq("P").to_numpy()
    original_p(calls.d.to_numpy()[mask], values[mask], stats)
    with dest.open("x") as f:
        json.dump(stats, f, indent=2, sort_keys=True)
        f.write("\n")
    print(dict(stats))


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
