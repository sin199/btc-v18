"""Event sweep over every integer millisecond. All date selection has already closed."""
import json
from pathlib import Path
import sys
import numpy as np

from .schedule import HERE, check, verify, read, save

L, H, DEADLINE, HORIZON = 120000, 300000, 10000, 1800000
S = np.arange(120, 301)
GRID = S*1000
WINDOWS, CALENDARS, POLICIES = ("primary", "recent"), ("Wait", "Swap"), ("X", "Guard")
EDGES = ("entry_ms", "entry", "end_ms", "end", "pre_sec", "hit_sec", "first_side")
SIDES = ("long", "short")


def read_tapes(data, label):
    offsets = data[label+"_bounds"]
    ts = data[label+"_ms"].cumsum(dtype=np.int64)
    px = data[label+"_price"].cumsum(dtype=np.int64)
    check(offsets[0] == 0 and offsets[-1] == len(ts) == len(px), label)
    check((ts >= L).all() and (ts < H+DEADLINE).all() and (px > 0).all(), "quote ranges")
    out = [(ts[a:b], px[a:b]) for a, b in zip(offsets, offsets[1:])]
    check(all((np.diff(t) > 0).all() for t, _ in out), "quote ordering")
    return out


def breakpoints(ms):
    # Trade at v is usable when v-9999 <= lag <= v, absent an earlier eligible trade.
    if not len(ms):
        return ms
    opens = np.r_[True, np.diff(ms) > DEADLINE]
    return np.concatenate((ms+1, ms[opens]-DEADLINE+1))


def pieces(a, b, available, expiry, placebo):
    raw = np.concatenate((GRID, breakpoints(a), breakpoints(b), [available, expiry, placebo, H+1]))
    bounds = np.unique(raw[(raw >= L) & (raw <= H+1)])
    return bounds[:-1], np.diff(bounds)


def lookup(ms, price, lag):
    i = np.searchsorted(ms, lag)
    times = np.r_[ms, H+DEADLINE][i]
    prices = np.r_[price, 0][i]
    valid = times < lag+DEADLINE
    return np.where(valid, times, 0), np.where(valid, prices, 0)


def seconds(t, a, b, ref, hi, lo):
    """Thirty minutes of one-second extremes starting at the scheduled receipt."""
    hi = np.asarray(hi, dtype=np.int64)*500
    lo = np.asarray(lo, dtype=np.int64)*500
    prior = np.flatnonzero((hi[:300] >= ref*501) | ((lo[:300] > 0) & (lo[:300] <= ref*499)))
    pre = np.where(S > prior[0], prior[0], -1) if len(prior) else np.full(len(S), -1)
    px = a[1][:, None]
    high = np.lib.stride_tricks.sliding_window_view(hi[120:], 1800)
    low = np.lib.stride_tricks.sliding_window_view(lo[120:], 1800)
    up = high >= px*501
    down = (low > 0) & (low <= px*499)
    either = up | down
    place = either.argmax(axis=1)
    at = np.where(either.any(axis=1) & (a[1] > 0), place, -1)
    cells = (np.arange(len(S)), place)
    sign = np.where(at >= 0, up[cells].astype(int)-down[cells].astype(int), 0)
    return np.column_stack([np.where(a[0] > 0, t+a[0], 0), a[1],
                            np.where(b[0] > 0, t+HORIZON+b[0], 0), b[1], pre, at, sign])


def differences(acc, left, values):
    flag = np.diff(values.astype(np.int16), prepend=np.int16(0))
    pos = np.flatnonzero(flag)
    # Each position in a single path is unique.
    acc[left[pos]-L] += flag[pos]


def attribution(left, entry, end, sign, good):
    fault = np.flatnonzero(~good)
    if not good[0] or not good[-1] or not len(fault):
        return -1, "na"
    i = fault[0]
    if not entry[i] or not end[i]:
        return int(left[i]), "unpriced"
    move_a = (end[0]-entry[i])*sign <= 0
    move_b = (end[i]-entry[0])*sign <= 0
    return int(left[i]), ("both" if move_a and move_b else "entry" if move_a
                          else "end" if move_b else "neither")


def account(row, a, b, hi, lo, grid):
    t, sign, ref, start, end, reverse = (int(row[k]) for k in
                                        ("d", "X", "anchor", "available", "expires", "reverse_expires"))
    left, length = pieces(a[0], b[0], start, end, reverse)
    t0, p = lookup(*a, left)
    t1, q = lookup(*b, left)
    idx = np.searchsorted(left, GRID)
    check(np.array_equal(left[idx], GRID) and length.sum() == H-L+1 and (length > 0).all(), "partition")
    obs = seconds(t, (t0[idx], p[idx]), (t1[idx], q[idx]), ref, hi, lo)
    priced = (p > 0) & (q > 0)
    direction = np.where(priced, np.sign(q-p), 0)
    right = direction*sign == 1
    timing = (left >= start) & (left < end)
    placebo = (left >= start) & (left < reverse)
    first_bad, cause = attribution(left, p, q, sign, right)
    result = dict(d=t, segments=len(left), first_correct=int(right[0]), last_correct=int(right[-1]),
                  both=int(right[0] and right[-1]), neither=int(not right[0] and not right[-1]),
                  right_ms=int(length[right].sum()), flat_ms=int(length[priced & (direction == 0)].sum()),
                  unpriced_ms=int(length[~priced].sum()), right_seconds=int(right[idx].sum()),
                  always=int(right.all()), never=int(not right.any()),
                  all_seconds=int(right[idx].all()), no_seconds=int(not right[idx].any()),
                  caught_late=int(first_bad >= 0),
                  missed_mid=int(not right[0] and not right[-1] and right.any()),
                  first_failure=first_bad, cause=cause,
                  flips=int(np.count_nonzero(np.diff(right))), side_changes=int(np.count_nonzero(np.diff(direction))),
                  same_direction=int(priced.all() and direction[0] != 0 and (direction == direction[0]).all()),
                  issued_ms=int(length[timing].sum()), kept_right_ms=int(length[timing & right].sum()),
                  reverse_ms=int(length[placebo].sum()), reverse_right_ms=int(length[placebo & right].sum()))
    for j, cal in enumerate(CALENDARS):
        if row[cal] != "1":
            continue
        by_side = grid[WINDOWS.index(row["window"]), j, :, int(sign == -1)]
        for k, sent in enumerate((np.ones_like(right), timing)):
            differences(by_side[k, 0], left, sent)
            differences(by_side[k, 1], left, sent & right)
    return result, obs


def fraction(a, b):
    return float(a/b) if b else ""


def statistics(records, final):
    summary, common = [], []
    for i, window in enumerate(WINDOWS):
        for j, calendar in enumerate(CALENDARS):
            group = [r for r in records if r["window"] == window and int(r[calendar])]
            for name, sign in (("all", 0), ("long", 1), ("short", -1)):
                pool = [r for r in group if not sign or int(r["X"]) == sign]
                count = len(pool)
                info = dict(window=window, calendar=calendar, side=name)
                acc = {k: sum(r[k] for r in pool) for k in
                       ("first_correct", "last_correct", "both", "neither", "always", "never", "all_seconds",
                        "no_seconds", "caught_late", "missed_mid", "same_direction", "unpriced_ms", "flat_ms")}
                causes = {k: sum(r["cause"] == k for r in pool) for k in ("entry", "end", "both", "neither", "unpriced")}
                check(acc["both"]-acc["always"] == acc["caught_late"] == sum(causes.values()) and
                      acc["neither"]-acc["never"] == acc["missed_mid"], "nested classification")
                summary.append(dict(**info, n=count, **acc, seconds_missed_failure=acc["all_seconds"]-acc["always"],
                                    seconds_missed_success=acc["no_seconds"]-acc["never"],
                                    **{"cause_"+k: v for k, v in causes.items()}))
                for k, policy in enumerate(POLICIES):
                    all_sides = final[i, j, k].astype(np.int64)
                    n, hits = all_sides.sum(axis=0) if not sign else all_sides[int(sign < 0)]
                    rate = np.divide(hits, n, out=np.full_like(n, np.nan, dtype=float), where=n > 0)
                    a, b = (np.nanargmin(rate), np.nanargmax(rate)) if np.any(n) else (0, 0)
                    check(hits.sum() == sum(r["right_ms" if k == 0 else "kept_right_ms"] for r in pool), "paired right")
                    check(n.sum() == (count*(H-L+1) if k == 0 else sum(r["issued_ms"] for r in pool)), "paired issued")
                    target = ""
                    if window == "primary" and sign == 0:
                        eligible = (n >= 600) & (10*hits >= 7*n)
                        for ns, hs in all_sides:
                            eligible &= (ns >= 100) & (10*hs >= 7*ns)
                        target = int(eligible.sum())
                    common.append(dict(**info, policy=policy, n_min=int(n.min()), n_max=int(n.max()),
                                       right_min=int(hits.min()), right_max=int(hits.max()), empty_ms=int((n == 0).sum()),
                                       worst_ms=int(a+L) if n[a] else "", worst_issued=int(n[a]),
                                       worst_right=int(hits[a]), worst=rate[a] if n[a] else "",
                                       best_ms=int(b+L) if n[b] else "", best_issued=int(n[b]),
                                       best_right=int(hits[b]), best=rate[b] if n[b] else "",
                                       mean_issued=n.mean(), mean_right=hits.mean(), weighted=fraction(hits.sum(), n.sum()),
                                       pass_ms=target))
    return summary, common


def run(dest):
    verify("PINS", "LOCK", "SOURCE", "BEFORE", "MARKET", "RULES", "METHOD")
    with np.load(HERE/"market/after.npz", allow_pickle=False) as z:
        ts = z["d"]
        a, b = read_tapes(z, "entry"), read_tapes(z, "end")
        h, l = z["high"], z["low"]
    schedule = list(read(HERE/"expiry.csv"))
    check(np.array_equal(ts, [int(r["d"]) for r in schedule]), "quotes and calls")
    check((h >= l).all() and (l >= 0).all() and ((h > 0) == (l > 0)).all(), "barrier ranges")
    check(len(schedule) < 32767, "counter capacity")
    delta = np.zeros((2, 2, 2, 2, 2, H-L+1), dtype=np.int16)
    paths, points = [], []
    for row, first, last, high, low in zip(schedule, a, b, h, l, strict=True):
        fields, block = account(row, first, last, high, low, delta)
        paths.append({**row, **fields})
        points.append(block)
    total = np.cumsum(delta, axis=-1, dtype=np.int16)
    check((total >= 0).all() and (total[..., 0, :] >= total[..., 1, :]).all(), "counters")
    slots, grid = statistics(paths, total)
    dest.mkdir()
    for name, table in (("paths", paths), ("stability", slots), ("delays", grid)):
        save(dest/(name+".csv"), table)
    np.savez_compressed(dest/"common.npz", counts=total, windows=WINDOWS, calendars=CALENDARS,
                        policies=POLICIES, sides=SIDES, metrics=("issued", "right"), lag_range=[L, H])
    np.savez_compressed(dest/"seconds.npz", values=np.stack(points), d=ts, lag_s=S, columns=EDGES)
    size = dict(slots=len(paths), simulated_delays=H-L+1, clock_pairs=len(paths)*(H-L+1),
                integer_pairs=len(paths)*len(S), segments=sum(r["segments"] for r in paths))
    (dest/"facts.json").write_text(json.dumps(size, sort_keys=True, indent=2)+"\n")
    print(size)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
