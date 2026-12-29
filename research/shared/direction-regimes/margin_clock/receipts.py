"""Measure both directions from the simulated arrival clock. No order placement."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .common import (HERE, M, START, PRIMARY, OLD, ROOT, TIMES, check, perp, verify, save, filehash,
                     write_json)


def first(data, q):
    i, offset = np.divmod(q-PRIMARY, M)
    check((offset == 0).all() and i.min() >= 0 and i.max() < len(data["delay"]), "UTC bounds")
    delta = data["delay"][i].astype("i8")
    price = data["price"][i].astype("i8")
    valid = (delta < 10000) & (price > 0)
    return np.where(valid, q+delta, 0), np.where(valid, price, 0), data["suspect"][i]


def find_barriers(high, low, base):
    # Exact basis points. A simultaneous touch on the first crossing bar is unresolved.
    up = high*500 >= base[:, None]*501
    down = low*500 <= base[:, None]*499
    any_hit = up | down
    t = np.argmax(any_hit, axis=1)
    r = np.arange(len(base))
    side = up[r, t].astype(int)-down[r, t].astype(int)
    offset = np.where(any_hit.any(axis=1), t, -1)
    return offset, side


def onset(bars, d, wait, start):
    k = (d - START)//M
    before = k[:, None]+np.arange(wait)
    after = k[:, None]+wait+np.arange(30)
    pre, _ = find_barriers(bars[before, 1], bars[before, 2], bars[k-1, 3])
    h, side = find_barriers(bars[after, 1], bars[after, 2], start)
    good = (bars[before, 4] > 0).all(1) & (bars[after, 4] > 0).all(1) & (start > 0)
    clear = good & (pre < 0) & (h >= 5) & (side != 0)
    return dict(pre=pre, at=np.where(start > 0, h, -1), first_side=np.where(start > 0, side, 0),
                path=good.astype(int), early=np.where(clear, side, 0))


def funding(start, end, good, f):
    stamps = f.event_ms.to_numpy(dtype=np.int64)
    check(np.all(np.diff(stamps) > 0), "fee order")
    left = np.searchsorted(stamps, start, side="right")
    right = np.searchsorted(stamps, end, side="right")
    check(np.isin((right-left)[good], [0, 1]).all(), "fee count")
    event = good & (right > left)
    fee = np.zeros(len(start))
    time = np.zeros(len(start), np.int64)
    j = left[event]
    time[event] = stamps[j]
    fee[event] = (f["mark"].to_numpy()[j]*f.rate.to_numpy()[j])*100.
    return time, fee


def calculate(orders, wait, bars, market, fees):
    d = orders.d.to_numpy(dtype="i8")
    recv = d + wait*M
    a, x, suspect_a = first(market, recv)
    b, y, suspect_b = first(market, recv+30*M)
    ok = (x > 0) & (y > 0)
    check((b[ok] > a[ok]).all(), "paired quotes")
    event, expense = funding(a, b, ok, fees)
    pre = onset(bars, d, wait, x)
    base = np.where(ok, x, np.nan)
    gain = (y-x)*10000/base
    debit = expense*10000/base
    traded = (x+y)/base
    actual = np.where(ok, np.sign(y-x), 0)
    return orders.assign(wait=wait, received=recv, entry_ms=a, price=x, end_ms=b, end=y,
                         suspect=(suspect_a | suspect_b).astype(int), priced=ok.astype(int),
                         actual=actual, event=event, move=gain, fee=debit, turnover=traded, **pre)


def run(inputs, destination):
    verify("INPUTS", "DESIGN", "MARKET", "CALENDAR", "FORECAST", "CONFIRM")
    orders = pd.read_csv(HERE/"locked/calls.csv")
    bars = perp(inputs)
    with np.load(OLD/"rank-market/first.npz", allow_pickle=False) as values:
        market = dict(values)
    fees = pd.read_csv(ROOT/"onset_clock/settlements.csv", float_precision="round_trip")
    frame = pd.concat([calculate(orders, w, bars, market, fees) for w in TIMES], ignore_index=True)
    # Only the observed timestamps and market path depend on d and wait, not on the model.
    check(not frame.duplicated(["age", "arm", "d", "wait"]).any(), "duplicate estimated price")
    destination.mkdir()
    save(frame, destination/"ledger.csv.gz")
    summary = dict(slots=len(orders), unique_times=orders.d.nunique(), priced=int(frame.priced.sum()),
                   cases=len(frame), fee_cases=int(frame.event.gt(0).sum()),
                   flat=int((frame.priced.eq(1) & frame.actual.eq(0)).sum()),
                   suspect=int(frame.suspect.sum()), path_missing=int(frame.path.eq(0).sum()),
                   file=filehash(destination/"ledger.csv.gz"))
    write_json(destination/"facts.json", summary)
    print(summary)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
