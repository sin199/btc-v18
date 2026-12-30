"""Evaluate the first 20 bp move and check exact endpoint eligibility where minutes cannot decide."""
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from margin_clock.common import M, START, PRIMARY, check, perp, save
from ...forecast import verify
from .requests import P, Q, ROOT

FIVE, THIRTY = 5*M, 30*M


def tape(cache, days):
    result = {}
    for day in days.itertuples(index=False):
        with np.load(cache/f"{day.date}-{day.key}.npz", allow_pickle=False) as data:
            a = data["trades"]
        check(sha256(a.tobytes()).hexdigest() == day.trades and len(a) == day.selected, "stored day")
        minute = a[:, 1]//M*M
        for t, i, n in zip(*np.unique(minute, return_index=True, return_counts=True), strict=True):
            result[int(t)] = a[i:i+n]
    return result


def hit(a, ref, sign=0):
    move = (a[:, 2]-ref)*500
    ix = np.flatnonzero(np.abs(move) >= ref if sign == 0 else sign*move >= ref)
    if len(ix) == 0:
        return (0, 0, 0, 0)
    i = ix[0]
    return (*a[i].tolist(), int(np.sign(move[i])))


def timely(start, end):
    # Closed 5 and 30 minute endpoints. Bounds straddling a cutoff require a tape read.
    if start >= FIVE and end <= THIRTY:
        return 1
    if end < FIVE or start > THIRTY:
        return 0
    raise ValueError(("uncertain lead", start, end))


def restored(series, raw, original):
    patched, changes = {}, []
    for t in sorted(raw):
        seq = raw[t]
        bar = (seq[0, 2], seq[:, 2].max(), seq[:, 2].min(), seq[-1, 2], len(seq))
        prev = tuple(series[(t-START)//M, [0, 1, 2, 3, 6]])
        patched[t] = bar
        if prev != bar:
            r = dict(start=t, grid_flag=int(original[(t-PRIMARY)//M]))
            for k, x, y in zip(["open", "high", "low", "close", "count"], prev, bar, strict=True):
                r["monthly_"+k], r["trades_"+k] = x, y
            changes.append(r)
    return patched, pd.DataFrame(changes)


def classify(row, grid, raw, bars, patches):
    d, r = row.d, row.received
    ix = (r-PRIMARY)//M
    x, y = int(grid["price"][ix]), int(grid["price"][ix+30])
    delay, after = int(grid["delay"][ix]), int(grid["delay"][ix+30])
    check(0 < min(x, y) and max(delay, after) < 10000, "required prices")
    e = r+delay
    start = (d-START)//M
    seq = bars[start-1:start+row.minutes+31, :4].copy()
    fixed = row.state == "unverified"
    if fixed:
        for i, t in enumerate(range(d-M, r+31*M, M)):
            seq[i] = patches[t][:4]
    check(seq[1+row.minutes, 0] == x and seq[-1, 0] == y, "entry and endpoint")
    before = seq[1:row.minutes+1]
    prior = np.any((500*before[:, 1] >= 501*seq[0, 3]) | (500*before[:, 2] <= 499*seq[0, 3]))
    movement = seq[1+row.minutes:-1]
    up = 500*movement[:, 1] >= 501*x
    down = 500*movement[:, 2] <= 499*x
    step, sign, first_id, first_ms, first_price = -1, 0, 0, 0, 0
    low = high = -1
    if (up | down).any():
        step = int((up | down).argmax())
        sign = int(up[step])-int(down[step])
        t = r+step*M
        low, high = max(0, t-e), t+M-1-e
        if fixed or not sign or (step == 5 and not prior):
            first_id, first_ms, first_price, found = hit(raw[t], x)
            check(found and (not sign or sign == found), ("first side", t, x))
            sign = found
            low = high = first_ms-e
    if not fixed:
        check(prior == (row.before >= 0) and step == row.first and
              (not row.polarity or sign == row.polarity), "minute reconfirmation")
    eligible = int(not prior and sign != 0 and timely(low, high))
    terminal = int(y > x)-int(y < x)
    sustain = int(bool(eligible) and sign == terminal)
    seen, verified, wave_id, wave_ms, wave_px, reference = 0, 1, 0, 0, 0, 0
    left = right = -1
    if row.wave:
        t = row.touch
        reference = int(bars[(row.anchor-START)//M, 0])
        left, right = t-e, t+M-1-e
        j = (row.anchor-PRIMARY)//M
        flagged = grid["suspect"][j:j+31].any()
        if flagged or t-r in (FIVE, THIRTY):
            wave_id, wave_ms, wave_px, found = hit(raw[t], reference, row.direction)
            verified = int(found == row.direction)
            if verified:
                left = right = wave_ms-e
        seen = int(verified and timely(left, right))
    return dict(window=row.window, month=row.month, d=d, rule=row.rule, paired=row.paired, treated=row.treated,
                lag=row.minutes, pred=row.side, received=r, entry_ms=e, entry=x,
                end_ms=r+THIRTY+after, end=y, actual=terminal, state=row.state, restored=int(fixed),
                prior=int(prior), step=step, sign=sign, first_id=first_id, first_ms=first_ms,
                first_px=first_price, low_ms=low, high_ms=high, early=eligible,
                sustained=sustain, was_sustained=row.sustained, anchor=row.anchor, touch=row.touch,
                direction=row.direction, ref=reference, wave_id=wave_id, wave_ms=wave_ms,
                wave_px=wave_px, left_ms=left, right_ms=right, verified=verified, wave=seen,
                before_anchor=seen*int(r <= row.anchor))


def expand(data):
    old = data[data.rule == "Original"].copy()
    usd = pd.read_csv(P.parent/"lock/calls.csv").set_index("d").USD
    return pd.concat([data, old.assign(rule="USD", pred=old.d.map(usd)),
                      data[data.rule.eq("Lead") & data.paired.eq(1)].assign(rule="Matched")],
                     ignore_index=True)


def totals(data):
    rows = []
    for (w, m, k), group in data.groupby(["window", "lag", "rule"]):
        for name, pred in (("all", 0), ("long", 1), ("short", -1)):
            a = group if pred == 0 else group[group.pred == pred]
            if a.empty:
                continue
            row = dict(window=w, minutes=m, rule=k, side=name, n=len(a), prior=a.prior.sum(),
                       hit=a.sign.ne(0).sum(), none=a.sign.eq(0).sum(), early=a.early.sum(),
                       sustained=a.sustained.sum(), added=(a.sustained > a.was_sustained).sum(),
                       removed=(a.sustained < a.was_sustained).sum(), matched=a.wave.sum(),
                       excluded=(a.touch.gt(0) & a.wave.eq(0)).sum(), before_anchor=a.before_anchor.sum())
            if k != "Control":
                correct = (a.sign == a.pred) & a.pred.ne(0)
                last = (a.actual == a.pred) & a.pred.ne(0)
                row.update(first_ok=correct.sum(), on_hit=correct.sum()/row["hit"] if row["hit"] else np.nan,
                           on_all=correct.mean(), final_ok=last.sum(), first_only=(correct & ~last).sum(),
                           final_only=(last & ~correct).sum(), early_ok=(correct & a.early.eq(1)).sum(),
                           sustained_ok=(correct & a.sustained.eq(1)).sum(),
                           same_wave=(a.wave.eq(1) & a.direction.eq(a.pred)).sum())
            rows.append(row)
    return pd.DataFrame(rows)


def overlap(data):
    populations = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    output = []
    for (window, m), frame in data.groupby(["window", "lag"]):
        q = populations[populations.window == window]
        for stage in ("wave", "before_anchor"):
            matches = frame[frame[stage] == 1]
            a = matches[matches.rule == "Original"].set_index("touch")
            b = matches[matches.rule == "Lead"].set_index("touch")
            check(a.index.is_unique and b.index.is_unique, "event keys")
            for label, side in (("all", 0), ("up", 1), ("down", -1)):
                pop = set(q[q.side == side].touch) if side else set(q.touch)
                x, y = pop.intersection(a.index), pop.intersection(b.index)
                same_a = pop.intersection(a[a.pred == a.direction].index)
                same_b = pop.intersection(b[b.pred == b.direction].index)
                output.append(dict(window=window, minutes=m, group=label, stage=stage, n=len(pop),
                                   only_old=len(x-y), only_new=len(y-x), both=len(x&y), neither=len(pop-x-y),
                                   old_ok=len(same_a), new_ok=len(same_b), old_opposite=len(x-same_a),
                                   new_opposite=len(y-same_b), old_missed=len(pop-same_a), new_missed=len(pop-same_b),
                                   correct_both=len(same_a&same_b)))
    return pd.DataFrame(output)


def run(bars, cache, dest):
    verify("PRECISION_INPUT", "MEASURE")
    base = perp(bars)
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as g:
        data = {k: g[k] for k in g.files}
    raw = tape(cache, pd.read_csv(Q/"source/days.csv"))
    patches, change = restored(base, raw, data["suspect"])
    paths = pd.read_csv(P/"timing/paths.csv.gz")
    rows = pd.DataFrame([classify(r, data, raw, base, patches) for r in paths.itertuples(index=False)])
    check(len(rows) == 4680 and not rows.duplicated(["rule", "d", "lag"]).any(), "study keys")
    summary = totals(expand(rows))
    events = overlap(rows)
    dest.mkdir()
    for frame, name in ((change, "anomalies.csv"), (rows, "paths.csv.gz"),
                        (summary, "summary.csv"), (events, "overlap.csv")):
        save(frame, dest/name)
    print("timing paths", len(rows), "rechecked", int(rows.restored.sum()), "differing bins", len(change))
    print(summary.query("window=='primary' and side=='all'").to_string(index=False))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
