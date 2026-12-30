"""Use raw trade ordering only for cases that can change a minute result."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from margin_clock.common import M, START, PRIMARY, check, save, perp
from .flow import HERE, verify
from .prints import read
from .receipts import market, side_hits


def cross(tape, level):
    up = 500*tape[:, 2] >= 501*level
    down = 500*tape[:, 2] <= 499*level
    where = np.flatnonzero(up | down)
    check(len(where), "expected crossing")
    k = int(where[0])
    return [int(tape[k, 0]), int(tape[k, 1]), int(tape[k, 2]), 1 if up[k] else -1]


def book(p, flags, snapshots, start, end):
    i = (start-START)//M
    j = (start-PRIMARY)//M
    n = (end-start)//M
    a = p[i:i+n, :4].copy()
    check((p[i:i+n, 4] > 0).all() and len(a) == n, "empty candle")
    for k in np.flatnonzero(flags[j:j+n]):
        r = snapshots[start+int(k)*M]
        a[k] = [r[0, 2], r[:, 2].max(), r[:, 2].min(), r[-1, 2]]
    return a


def one(row, p, flags, snapshots):
    x, y, r = row.entry, row.end, row.received
    entry = row.entry_ms
    check(x > 0 and y > 0 and 0 <= entry-r < 10000, "entry prints")
    a = book(p, flags, snapshots, row.d-M, r+30*M)
    check(a[row.minutes+1, 0] == x, "entry alignment")
    pre = a[1:row.minutes+1]
    after = a[row.minutes+1:]
    before, _ = side_hits(pre[:, 1], pre[:, 2], a[0, 3])
    first, side = side_hits(after[:, 1], after[:, 2], x)
    trade, when, cents = 0, 0, 0
    if first == 5 or (first >= 0 and side == 0):
        trade, when, cents, side = cross(snapshots[r+first*M], x)
    check(first < 0 or side != 0, "first-touch order")
    five = (first >= 6) or (first == 5 and when-entry >= 5*M)
    ready = before == -1 and five
    late = ready and row.actual == side
    out = dict(before_exact=before, first_exact=first, side_exact=side, first_id=trade, first_ms=when,
               first_cents=cents, full5=int(five), timely=int(ready), sustained_exact=int(late),
               strict_exact=int(late and side == row.First), first_right=int(side == row.First),
               early_right=int(ready and side == row.First), enrolled=int(side != 0))
    wave = row.wave_start
    wt, wid, wc = 0, 0, 0
    kept = bool(wave)
    if wave:
        g = book(p, flags, snapshots, row.anchor_start, row.anchor_start+31*M)
        z, k = side_hits(g[:30, 1], g[:30, 2], g[0, 0])
        check(row.anchor_start+z*M == wave and k == row.side_start, "wave consistency")
        if wave-r in (5*M, 30*M):
            wid, wt, wc, which = cross(snapshots[wave], g[0, 0])
            check(which == k, "wave direction")
            kept = 5*M <= wt-entry <= 30*M
        else:
            check(5*M < wave-r < 30*M, "wave interior")
    out.update(wave_id=wid, wave_ms=wt, wave_cents=wc, valid_wave=int(kept),
               covered=int(kept and row.First == row.side_start),
               opposite=int(kept and row.First == -row.side_start),
               by_anchor=int(kept and entry <= row.anchor_start),
               correct_by_anchor=int(kept and entry <= row.anchor_start and row.First == row.side_start))
    return out


def group(panel):
    rows = []
    for (w, clock, lag), batch in panel.groupby(["window", "clock", "minutes"]):
        for name, sign in [("all", 0), ("long", 1), ("short", -1)]:
            a = batch if not sign else batch[batch.First == sign]
            x = dict(window=w, clock=clock, minutes=lag, side=name, n=len(a))
            for key in ("enrolled", "first_right", "timely", "early_right", "sustained_exact", "strict_exact",
                        "valid_wave", "covered", "opposite", "by_anchor", "correct_by_anchor"):
                x[key] = int(a[key].sum())
            x.update(no_hit=len(a)-x["enrolled"], first_rate=x["first_right"]/x["enrolled"],
                     first_all=x["first_right"]/len(a), changed_touch=int((a.touch_side != a.side_exact).sum()),
                     minute_ok=int((a.First == a.touch_side).sum()),
                     lost5=int(((a.first_exact == 5) & a.full5.eq(0) & a.before_exact.lt(0)).sum()),
                     strict_minute=int((a.sustained & a.First.eq(a.touch_side)).sum()),
                     lost_wave=int((a.wave_start.gt(0) & a.valid_wave.eq(0)).sum()))
            rows.append(x)
    return pd.DataFrame(rows)


def run(bars, cache, dest):
    verify("ORIGIN", "PRICE", "TAPE", "RESULT", "PRECISE")
    p, flags, prints = perp(bars), market()[3], read(cache)
    data = pd.read_csv(HERE/"results/joined.csv.gz")
    points = data[(data.clock != "Old") & data.minutes.isin([2, 5])].reset_index(drop=True)
    answers = pd.DataFrame([one(r, p, flags, prints) for r in points.itertuples()])
    keys = ("clock window month d minutes received entry_ms entry end_ms end First actual before first state "
            "touch_side sustained wave_start side_start anchor_start").split()
    panel = pd.concat([points[keys], answers], axis=1)
    summary = group(panel)
    edges = panel[(panel.wave_ms != 0) | (panel.first_ms != 0) | panel.state.isin(["unknown", "both"])]
    dest.mkdir()
    save(panel, dest/"times.csv.gz")
    save(edges, dest/"edges.csv")
    save(summary, dest/"summary.csv")
    print(summary[summary.side == "all"].to_string(index=False))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
