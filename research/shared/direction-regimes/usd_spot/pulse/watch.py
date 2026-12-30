"""Post-result timing diagnostics. Separate later crossings from moves not yet underway."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from margin_clock.common import PRIMARY, M, START, check, perp, save
from ..forecast import ROOT, HERE, verify

P = HERE/"pulse"
COUNTS = ["n", "unverified", "prior_hit", "fast_hit", "two_sided", "no_hit", "late_one",
          "sustained", "correct", "wave", "before_anchor", "after_anchor", "aligned"]


def schedule():
    groups = pd.read_csv(P/"matched.csv")
    issued = pd.read_csv(P/"lock/signals.csv")
    old = pd.read_csv(HERE/"lock/calls.csv")
    old = old[old.Swap == 1]
    check(issued.d.equals(groups.d), "match order")
    new = issued[["window", "month", "d", "Lead"]].rename(columns={"Lead": "side"}).assign(
        rule="Lead", treated=issued.d, paired=groups.match.gt(0)*1)
    ctrl = groups[groups.match > 0]
    prior = pd.DataFrame(dict(window=ctrl.window, month=issued.month.loc[ctrl.index], d=ctrl.match, side=0,
                              rule="Control", treated=ctrl.d, paired=1))
    base = old[["window", "month", "d", "X"]].rename(columns={"X": "side"}).assign(
        rule="Original", treated=old.d, paired=0)
    return pd.concat([new, prior, base], ignore_index=True)


def crossing(p, signs, row, minutes, arrival, waves):
    last = int(row.d)
    received = last+minutes*M
    d, r, i = (last-START)//M, (received-START)//M, (received-PRIMARY)//M
    high, low = p[d:r+30, 1], p[d:r+30, 2]
    start = p[d-1, 3]
    check(start > 0 and r+30 < len(p) and i >= 0, "price window")
    price, delay, flags = arrival
    x, y = int(price[i]), int(price[i+30])
    unverified = (delay[i] >= 10_000 or delay[i+30] >= 10_000 or not x or not y or
                  (p[d-1:r+31, 4] <= 0).any() or flags[i-minutes-1:i+31].any() or
                  x != p[r, 0] or y != p[r+30, 0])
    before = -1
    first = -1
    polarity = 0
    if unverified:
        state = "unverified"
    else:
        pre = (500*high[:minutes] >= 501*start) | (500*low[:minutes] <= 499*start)
        if pre.any():
            before = int(pre.argmax())
        up = 500*high[minutes:] >= 501*x
        down = 500*low[minutes:] <= 499*x
        if (up | down).any():
            first = int((up | down).argmax())
            polarity = int(up[first])-int(down[first])
        if before >= 0:
            state = "prior_hit"
        elif first < 0:
            state = "no_hit"
        elif not polarity:
            state = "two_sided"
        elif first < 5:
            state = "fast_hit"
        else:
            state = "late_one"
    sustained = state == "late_one" and polarity*(y-x) > 0
    times, anchors, sides = waves[row.window]
    j = np.searchsorted(times, received+5*M)
    wave = j < len(times) and times[j] <= received+30*M
    anchor, touch, direction = (int(anchors[j]), int(times[j]), int(sides[j])) if wave else (0, 0, 0)
    return dict(minutes=minutes, received=received, state=state, before=before, first=first,
                polarity=polarity, sustained=int(sustained), correct=int(sustained and polarity == signs),
                wave=int(wave), anchor=anchor, touch=touch, direction=direction,
                before_anchor=int(wave and received <= anchor), after_anchor=int(wave and received > anchor),
                aligned=int(wave and signs == direction))


def summarize(table):
    rows = []
    for (window, m), data in table.groupby(["window", "minutes"]):
        groups = {"All": data[data.rule == "Lead"], "Original": data[data.rule == "Original"],
                  "Matched": data[(data.rule == "Lead") & data.paired.eq(1)],
                  "Control": data[data.rule == "Control"]}
        for label, a in groups.items():
            z = {key: int((a.state == key).sum()) for key in COUNTS[1:7]}
            check(sum(z.values()) == len(a), "paths")
            z.update({k: int(a[k].sum()) for k in COUNTS[7:]})
            if label == "Control":
                z.update(correct=None, aligned=None)
            rows.append(dict(window=window, minutes=m, group=label, n=len(a), **z,
                             crossed_rate=z["wave"]/len(a), sustained_rate=z["sustained"]/len(a)))
    return pd.DataFrame(rows)


def intervals(frame):
    rng = np.random.default_rng(30122603)
    draw = rng.integers(0, 30, (20_000, 30))
    rows, by_month = [], []
    months = pd.date_range("2023-12", periods=30, freq="MS").strftime("%Y-%m")
    for lag in (2, 5):
        main = frame[frame.window.eq("primary") & frame.paired.eq(1) & frame.minutes.eq(lag)]
        a, b = [main[main.rule == method].set_index("treated").sort_index() for method in ("Lead", "Control")]
        check(a.month.equals(b.month) and a.index.is_unique, "matching")
        for name in ["wave", "sustained"]:
            x = pd.DataFrame(dict(month=a.month, n=1, issued=a[name], control=b[name],
                                  plus=(a[name] > b[name])*1, minus=(a[name] < b[name])*1))
            m = x.groupby("month").sum().reindex(months, fill_value=0)
            n = m.n.to_numpy()[draw].sum(axis=1)
            delta = (m.issued-m.control).to_numpy()
            check((n > 0).all(), "empty bootstrap draw")
            sample = delta[draw].sum(axis=1)/n
            l, h = np.quantile(sample, [.025, .975])
            rows.append(dict(minutes=lag, metric=name, n=len(a), issued=int(a[name].sum()),
                             control=int(b[name].sum()), plus=int(m.plus.sum()), minus=int(m.minus.sum()),
                             diff=delta.sum()/len(a), low=l, high=h, draws=len(n), seed=30122603))
            by_month.append(m.rename_axis("month").reset_index().assign(minutes=lag, metric=name))
    return pd.DataFrame(rows), pd.concat(by_month, ignore_index=True)


def run(folder, dest):
    verify("MATCH_LOCK", "WATCH_CODE")
    p = perp(folder)
    roster = schedule()
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        market = [z[name] for name in ("price", "delay", "suspect")]
    ref = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    waves = {w: g.sort_values("touch")[["touch", "anchor", "side"]].to_numpy().T
             for w, g in ref.groupby("window")}
    frames = []
    for lag in (2, 5):
        rows = [crossing(p, q.side, q, lag, market, waves) for q in roster.itertuples(index=False)]
        frames.append(pd.concat([roster, pd.DataFrame(rows)], axis=1))
    out = pd.concat(frames, ignore_index=True)
    summary = summarize(out)
    paired, monthly = intervals(out)
    dest.mkdir()
    save(out, dest/"paths.csv.gz")
    save(summary, dest/"summary.csv")
    save(paired, dest/"paired.csv")
    save(monthly, dest/"months.csv")
    print(paired.to_string(index=False))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
