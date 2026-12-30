"""Market-only path labelling. The calendar table is read without any predicted signs."""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from margin_clock.common import M, START, PRIMARY, RECENT, END, check, perp, save
from .flow import HERE, ROOT, verify

LAGS = (2, 5, 7, 10)
DAY = 1440*M
WINDOWS = {"primary": (PRIMARY, RECENT), "recent": (RECENT, END)}


def market():
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        return tuple(z[k].astype(np.int64) for k in ("price", "delay", "count", "suspect"))


def waves():
    a = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    return {w: a.loc[a.window.eq(w)].sort_values("touch").reset_index(drop=True) for w in WINDOWS}


def cash():
    a = pd.read_csv(ROOT/"onset_clock/settlements.csv", dtype=str)
    return a.event_ms.astype("int64").to_numpy(), np.array([
        float(100*Decimal(row.mark)*Decimal(row.rate)) for row in a.itertuples()])


def find_wave(touch, r, offset=0):
    j = np.searchsorted(touch, r+5*M-offset)
    return int(j) if j < len(touch) and touch[j]+offset-r <= 30*M else -1


def side_hits(high, low, base):
    top, bottom = (high-base)*500 >= base, (base-low)*500 >= base
    found = np.flatnonzero(top | bottom)
    if not len(found):
        return -1, 0
    i = int(found[0])
    return i, int(top[i])-int(bottom[i])


def path(opened, end, high, low, origin, lag, pre_bad, post_bad, live):
    before, pre_side = side_hits(high[:lag], low[:lag], origin)
    first, side = side_hits(high[lag:], low[lag:], opened) if opened else (-1, 0)
    early = not pre_bad and before < 0
    if not opened or post_bad:
        state, side = "unknown", 0
    elif first < 0:
        state = "untouched"
    elif not side:
        state = "both"
    else:
        state = "single"
    actual = int(np.sign(end-opened)) if live else 0
    eligible = int(early and state == "single" and first >= 5)
    return dict(before=before, pre_side=pre_side, pre_bad=int(pre_bad), post_bad=int(post_bad),
                fresh=int(early), first=first, state=state, touch_side=side, actual=actual,
                eligible=eligible, sustained=int(eligible and side == actual))


def pricing(x, y, a, b, funding):
    t, rates = funding
    if not x or not y:
        return dict(event=0, move=np.nan, fee=np.nan, turns=np.nan)
    lo, hi = np.searchsorted(t, (a, b), side="right")
    check(0 <= hi-lo <= 1 and a < b, "settlement count")
    return dict(event=int(t[lo]) if hi > lo else 0, move=1e4*(y-x)/x,
                fee=1e4*float(rates[lo:hi].sum())/x, turns=(x+y)/x)


def one(row, lag, bars, tape, funding, wave, needed):
    price, delay, count, flag = tape
    d = int(row.d)
    r = d+lag*M
    a, i, j = (d-START)//M, (r-START)//M, (r-PRIMARY)//M
    check(d % M == 0 and PRIMARY <= d-M and r+31*M <= WINDOWS[row.window][1], "evaluation clock")
    x, y = [int(price[t]) if delay[t] < 10000 and count[t] > 0 else 0 for t in (j, j+30)]
    e, f = (r+int(delay[j]) if x else 0), (r+30*M+int(delay[j+30]) if y else 0)
    pre_bad = flag[j-lag-1:j].any() or (bars[a-1:i, 4] <= 0).any()
    post_bad = flag[j:j+30].any() or (bars[i:i+30, 4] <= 0).any() or x != bars[i, 0]
    out = path(x, y, bars[a:i+30, 1], bars[a:i+30, 2], bars[a-1, 3], lag, pre_bad, post_bad, x and y)
    rate = pricing(x, y, e, f, funding)
    times = wave["touch"]
    links = {}
    for tag, delta in (("start", 0), ("last", 59000)):
        idx = find_wave(times, r, delta)
        links["wave_"+tag] = int(times[idx]) if idx >= 0 else 0
        links["side_"+tag] = int(wave["side"][idx]) if idx >= 0 else 0
        links["anchor_"+tag] = int(wave["anchor"][idx]) if idx >= 0 else 0
    if lag in (2, 5) and row.clock in ("Q", "P"):
        # A receipt print is 0 to 9999 ms after r. Only minutes +5 and +30
        # can cross the respective threshold when we use actual print times.
        if pre_bad or post_bad or flag[j+30]:
            for k in range(j-lag-1, j+31):
                if count[k] > 0:
                    needed[PRIMARY+k*M].add("path_flag")
        if out["first"] == 5:
            needed[r+5*M].add("five")
        if out["state"] == "both":
            needed[r+out["first"]*M].add("double")
        idx = find_wave(times, r)
        if idx >= 0:
            t = int(times[idx])
            if t-r in (5*M, 30*M):
                needed[t].add("wave_edge")
            start = (int(wave["anchor"][idx])-PRIMARY)//M
            if flag[start:start+31].any():
                for k in range(start, start+31):
                    if count[k] > 0:
                        needed[PRIMARY+k*M].add("wave_flag")
    return dict(clock=row.clock, d=d, window=row.window, month=row.month, minutes=lag, received=r,
                entry_ms=e, end_ms=f, entry=x, end=y, flags=int(flag[j]+flag[j+30]),
                **rate, **out, **links)


def schedule():
    base = pd.read_csv(HERE/"lock/calls.csv", usecols=["clock", "d", "window", "month"])
    orig = pd.read_csv(ROOT/"usd_spot/lock/calls.csv", usecols=["window", "month", "d", "Swap"])
    orig = orig[orig.Swap == 1].drop(columns="Swap").assign(clock="Old")
    check(not orig.d.duplicated().any() and len(orig) == 850, "historical benchmark")
    return pd.concat([base, orig], ignore_index=True)


def run(folder, dest):
    verify("ORIGIN", "LOCK", "EXTRA", "REFIT", "PATHS")
    frame = schedule()
    wanted = defaultdict(set)
    for d in frame[frame.clock.eq("Q")].groupby("month").d.min():
        wanted[int(d)+2*M].add("monthly")
    book = {w: {k: a[k].to_numpy() for k in ("touch", "side", "anchor")} for w, a in waves().items()}
    data, tape, rates = perp(folder), market(), cash()
    rows = [one(row, lag, data, tape, rates, book[row.window], wanted)
            for row in frame.itertuples(index=False) for lag in LAGS]
    out = pd.DataFrame(rows)
    bins = pd.DataFrame([dict(start=t, date=pd.Timestamp(t, unit="ms", tz="UTC").strftime("%Y-%m-%d"),
                              minute=(t % DAY)//M, tasks="|".join(sorted(labels)))
                         for t, labels in sorted(wanted.items())])
    check(not out.duplicated(["clock", "d", "minutes"]).any() and len(out) == len(frame)*4, "paths")
    dest.mkdir()
    save(out, dest/"prices.csv.gz")
    save(bins, dest/"bins.csv")
    print("paths", len(out), "requested minutes", len(bins), "source days", bins.date.nunique())
    print(bins.tasks.value_counts().to_string())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
