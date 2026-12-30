"""Reconstruct minute outcomes from raw prices, not from the scoring implementation."""
from bisect import bisect_left, bisect_right
from decimal import Decimal
from math import isclose
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .audit_source import HERE, ROOT, S, E, M, require, read, write

A, B = 1701388800000, 1780272000000
RANGES = dict(primary=(A, B), recent=(B, E))


def agree(x, y):
    if (pd.isna(x) or x == "") and (pd.isna(y) or y == ""):
        return True
    return isclose(float(x), float(y), abs_tol=1e-10, rel_tol=1e-12)


def episodes(p):
    records = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    groups = {}
    for tag, (start, stop) in RANGES.items():
        events = []
        begin, finish = (start-S)//M, (stop-S)//M
        anchor = np.arange(begin, finish-30, 5)
        seed = p[anchor, 0]
        end = p[anchor+30, 0]
        active = np.minimum.reduce([p[anchor+i, 4] for i in range(31)]) > 0
        valid = active & ((500*np.abs(end-seed)) >= seed)
        for u in anchor[valid]:
            base, last = int(p[u, 0]), int(p[u+30, 0])
            j, side = first_cross(p, u, u+30, base)
            if j >= 5 and (last-base)*side > 0:
                events.append((int(S+(u+j)*M), int(S+u*M), side))
        keep = []
        for e in sorted(events):
            if not keep or e[0]-keep[-1][0] >= 3600000:
                keep.append(e)
        ref = records[records.window == tag][["touch", "anchor", "side"]]
        require(np.array_equal(keep, ref), ("episode catalog", tag))
        groups[tag] = keep
    return groups


def first_cross(p, start, stop, price):
    for j in range(start, stop):
        up = int(p[j, 1])*500 >= price*501
        dn = int(p[j, 2])*500 <= price*499
        if up or dn:
            return j-start, int(up)-int(dn)
    return -1, 0


def data(folder):
    p = np.load(folder/"perp.npy", allow_pickle=False, mmap_mode="r")
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        price, delay, count, flags = tuple(z[k].astype(np.int64) for k in ("price", "delay", "count", "suspect"))
    settles = {int(x["event_ms"]): Decimal(100)*Decimal(x["rate"])*Decimal(x["mark"])
               for x in read(ROOT/"onset_clock/settlements.csv")}
    orig = p[(A-S)//M:]
    bad = (orig[:, 6] != count) | ((count > 0) & (orig[:, 0] != price))
    require(np.array_equal(bad, flags), "coverage exceptions")
    return p, price, delay, flags, settles, sorted(settles)


def entry(q, t):
    k = (t-A)//M
    if q[2][k] >= 10000:
        return 0, 0
    return int(q[1][k]), int(t+q[2][k])


def inspect(q, d, lag, events):
    p, _, _, bad, payments, times = q
    r = d+lag*M
    x, u = entry(q, r)
    y, v = entry(q, r+30*M)
    t, j = (d-S)//M, (r-S)//M
    s = (r-A)//M
    pre = bool(bad[s-lag-1:s].sum() or p[t-1:j, 4].min() <= 0)
    post = bool(bad[s:s+30].sum() or p[j:j+30, 4].min() <= 0 or x != p[j, 0])
    before, prev = first_cross(p, t, j, int(p[t-1, 3]))
    first, sign = first_cross(p, j, j+30, x) if x else (-1, 0)
    if post or not x:
        state = "unknown"
        sign = 0
    else:
        state = "untouched" if first < 0 else "both" if not sign else "single"
    fresh = not pre and before < 0
    eligible = fresh and bool(sign) and first >= 5
    actual = (int(y > x)-int(y < x)) if x*y else 0
    nums = dict(entry_ms=u, end_ms=v, received=r, entry=x, end=y, before=before, pre_side=prev,
                first=first, pre_bad=int(pre), post_bad=int(post), fresh=int(fresh), state=state,
                actual=actual, touch_side=sign, eligible=int(eligible), sustained=int(eligible and actual == sign),
                flags=int(bad[s])+int(bad[s+30]))
    lo, hi = bisect_right(times, u), bisect_right(times, v)
    event = times[lo] if x*y and hi > lo else 0
    nums["event"] = event
    raw = {}
    if x*y:
        raw = dict(move=Decimal(10000)*(y-x)/x, turns=Decimal(x+y)/x,
                   fee=Decimal(10000)*payments.get(event, 0)/x)
    for suffix, delta in (("start", 0), ("last", 59000)):
        k = bisect_right(events, (r+1800000-delta, E+1, 2))-1
        triple = events[k] if k >= 0 and events[k][0]+delta >= r+300000 else (0, 0, 0)
        nums["wave_"+suffix], nums["anchor_"+suffix], nums["side_"+suffix] = triple
    return nums, raw


def check_path(q, row, events):
    expected, rates = inspect(q, int(row.d), int(row.minutes), events[row.window])
    for key, value in expected.items():
        require(getattr(row, key) == value, (row.d, row.minutes, key, getattr(row, key), value))
    for field in ("move", "turns", "fee"):
        require(agree(getattr(row, field), rates.get(field, None)), ("amounts", field, row.d))
    return rates


def forecasts():
    calls = {(r["clock"], int(r["d"])): r for r in read(HERE/"lock/calls.csv")}
    for x in read(HERE/"transfer/extra.csv"):
        calls[x["clock"], int(x["d"])].update(x)
    for x in read(ROOT/"usd_spot/lock/calls.csv"):
        if int(x["Swap"]):
            calls["Old", int(x["d"])] = dict(X=x["X"], block=x["block"], window=x["window"],
                                           prior_block=0, month=x["month"])
    return calls


def run(folder, dest):
    q = data(folder)
    events = episodes(q[0])
    rows = forecasts()
    ledger = pd.read_csv(HERE/"results/joined.csv.gz")
    pairs = {(x, d, m) for x, d in rows for m in [2, 5, 7, 10]}
    fields = "block prior_block First Base Close WithQ AgainstQ WithP AgainstP Fade15 Fade60 Long Short CloseBase Prior Agree X"
    for row in ledger.itertuples(index=False):
        pairs.remove((row.clock, row.d, row.minutes))
        f = rows[row.clock, row.d]
        require(row.month == f["month"] and row.window == f["window"], "source period")
        require(all(int(f.get(k, 0)) == getattr(row, k) for k in fields.split()), "dated forecast")
        check_path(q, row, events)
    require(not pairs, "all ordered slots")
    write(dest, dict(episodes={k: len(a) for k, a in events.items()}, forecasts=len(rows),
                     paths=len(ledger), referenced=2*len(ledger), missing=int(ledger.move.isna().sum()),
                     settlements=int(ledger.event.ne(0).sum()), endpoint_flags=int(ledger["flags"].sum()),
                     bad_pre=int(ledger.pre_bad.sum()), bad_post=int(ledger.post_bad.sum()), errors=0))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
