"""Revalue locked LC04 predictions. This module never fits or chooses a cutoff."""
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from data import CUT, M, DAY, EPOCH, FUND, WAVES, source, check, save, bars, quotes

HERE = Path(__file__).resolve().parent
ARMS = ("A", "B", "C", "R")


def locked(out):
    for line in (HERE / "LOCK.sha256").read_text().splitlines():
        expected, f = line.split()
        check(hashlib.sha256((out / Path(f).name).read_bytes()).hexdigest() == expected, f)
    q = pd.read_csv(out / "calls.csv")
    check(q.t.diff().dropna().ge(60*M).all() and q.side.isin([-1, 1]).all(), "schedule")
    check(q[["A", "B", "C"]].isin([0, 1]).all().all(), "missing decision")
    q["R"] = 1
    q["month"] = pd.to_datetime(q.t, utc=True, unit="ms").dt.strftime("%Y-%m")
    return q


def touches(b, ref):
    return (b[:, 1]-ref)*500 >= ref, (ref-b[:, 2])*500 >= ref


def path(t, s, lag, tape, market, payments):
    price, ms, bad = market
    origin = (t-CUT[0])//M
    i, j = origin+lag, origin+lag+30
    x, y = int(price[i]), int(price[j])
    ref = int(tape[origin-1, 3])
    fresh = int(x > 0 and not bad[origin-1:i].any()
                and not np.any(touches(tape[origin:i], ref))
                and abs(x-ref)*500 < ref)
    first, touch, state = -2, 0, "unknown"
    if x and not bad[i:j].any():
        up, dn = touches(tape[i:j], x)
        indices = np.flatnonzero(up | dn)
        if len(indices):
            first = int(indices[0])
            touch = int(up[first])-int(dn[first])
            if not touch:
                state = "double"
            elif first > 5 or (first == 5 and ms[i+first] >= ms[i]):
                state = "confirmed"
            elif first < 5 or abs(int(tape[i+first, 0])-x)*500 >= x:
                state = "early"
            else:
                state = "uncertain"
        else:
            first, state = -1, "timeout"
    actual, events = 0, 0
    gross = funding = np.nan
    if x and y:
        actual = int(np.sign(y-x))
        gross = 10000*s*(y-x)/x
        clocks = [t+lag*M+ms[i], t+(lag+30)*M+ms[j]]
        a, b = np.searchsorted(payments[0], clocks, side="right")
        events = b-a
        funding = s*payments[1][a:b].sum()*10000/x
    hit = int(actual == s)
    strict = int(hit and fresh and touch == s and state == "confirmed")
    return dict(t=t, lag=lag, side=s, entry=x, exit=y, entry_ms=ms[i], exit_ms=ms[j],
                actual=actual, hit=hit, fresh=fresh, first=first, touch=touch,
                state=state, strict=strict, events=events, gross=gross, funding=funding,
                net14=gross-funding-14, net30=gross-funding-30)


def observations(q, folder, arc):
    perp = bars(folder, "perp")
    market = quotes(arc, perp)
    tape = perp[(CUT[0]-EPOCH)//M:]
    f = pd.read_csv(source(arc, FUND), float_precision="round_trip")
    check(f.event_ms.is_unique and f.event_ms.is_monotonic_increasing, "funding clock")
    payments = (f.event_ms.to_numpy(), (f.mark*f.rate*100).to_numpy())
    rows = [path(u.t, u.side, d, tape, market, payments)
            for u in q.itertuples() for d in (2, 5)]
    df = pd.DataFrame(rows)
    for name, field in (("both", "hit"), ("joint", "strict")):
        df[name] = df.groupby("t")[field].transform("min")
    return df


def metrics(u):
    return dict(n=len(u), hits=u.hit.sum(), accuracy=u.hit.mean(),
                opposite=(u.actual == -u.side).sum(), both=u.both.sum(),
                strict=u.strict.sum(), joint=u.joint.sum(), fresh=u.fresh.sum(),
                first_right=(u.touch == u.side).sum(), first_wrong=(u.touch == -u.side).sum(),
                unknown=(u.state == "unknown").sum(), double=(u.state == "double").sum(),
                early=(u.state == "early").sum(), timeout=(u.state == "timeout").sum(),
                uncertain=(u.state == "uncertain").sum(), missing=u.gross.isna().sum(),
                events=u.events.sum(), gross=u.gross.mean(), funding=u.funding.mean(),
                net14=u.net14.mean(), net30=u.net30.mean())


def coverage(signals, w, lag):
    receipt = signals.t.to_numpy()+lag*M
    touch = w.touch.to_numpy()
    pos = np.searchsorted(receipt, touch-29*M)
    mask = pos < np.searchsorted(receipt, touch-5*M, side="right")
    idx = pos[mask]
    correct = signals.side.to_numpy()[idx] == w.side.to_numpy()[mask]
    late = receipt[idx] > w.anchor.to_numpy()[mask]
    return dict(waves=len(w), caught=correct.sum(), late=(correct & late).sum(),
                wrong=(~correct).sum(), silent=(~mask).sum())


def intervals(frame):
    n = int((CUT[-1]-CUT[4])//DAY)
    check(n == 730, "unexpected length")
    starts = np.random.default_rng(2404).integers(n, size=(10000, (n+6)//7))

    def block_sum(days):
        prefix = np.r_[0, np.cumsum(np.r_[days, days[:6]])]
        a, b = starts[:, :-1], starts[:, -1]
        return ((prefix[a+7]-prefix[a]).sum(axis=1) +
                prefix[b+1+(n-1)%7]-prefix[b])

    for lag, u in frame.groupby("lag"):
        ratios = {}
        for arm in ARMS:
            sel = u[u[arm] == 1]
            day = (sel.t.to_numpy()-CUT[4])//DAY
            count = block_sum(np.bincount(day, minlength=n))
            check((count > 0).all(), "undefined resample")
            num = block_sum(np.bincount(day, minlength=n, weights=sel.hit))
            ratios[arm] = np.r_[sel.hit.mean(), num/count]
        for arm in ARMS:
            delta = ratios["A"] if arm == "A" else ratios["A"]-ratios[arm]
            lo, hi = np.quantile(delta[1:], [0.025, 0.975])
            yield dict(lag=lag, contrast="A" if arm == "A" else "A-"+arm,
                       estimate=delta[0], lo=lo, hi=hi)


def report(frame, w):
    summary, recent, monthly, waves, overlap = [], [], [], [], []
    months = pd.date_range("2024-12", periods=24, freq="MS").strftime("%Y-%m")
    for lag, u in frame.groupby("lag"):
        check(u.t.is_monotonic_increasing and u.t.is_unique, "wave clock")
        for arm in ARMS:
            selected = u[u[arm] == 1]
            key = dict(model=arm, lag=lag)
            for side in (0, 1, -1):
                sample = selected if not side else selected[selected.side == side]
                events = w if not side else w[w.side == side]
                summary.append(dict(**key, side=side, **metrics(sample)))
                recent.append(dict(**key, side=side, **metrics(sample[sample.block >= 10])))
                waves.append(dict(**key, side=side, **coverage(selected, events, lag)))
            for month in months:
                v = selected[selected.month == month]
                monthly.append(dict(**key, month=month, longs=(v.side == 1).sum(),
                                    shorts=(v.side == -1).sum(), **metrics(v)))
        for a, b in [(1, 1), (1, 0), (0, 1), (0, 0)]:
            v = u[(u.A == a) & (u.B == b)]
            for s in (0, 1, -1):
                subset = v if not s else v[v.side == s]
                overlap.append(dict(lag=lag, A=a, B=b, side=s, **metrics(subset)))
    return dict(summary=summary, recent=recent, month=monthly, waves=waves,
                overlap=overlap, intervals=list(intervals(frame)))


def main(folder, arc, out):
    q = locked(out)
    paths = observations(q, folder, arc)
    w = pd.read_csv(source(arc, WAVES))
    w = w[(w.touch >= CUT[4]) & (w.touch < CUT[-1])]
    check(len(w) == 10314 and w.touch.is_unique, "wave catalog")
    df = paths.merge(q, on=["t", "side"], how="left", validate="many_to_one")
    check(len(paths) == 2*len(q) and not df.A.isna().any(), "pairing")
    reports = report(df, w)
    save(paths, out, "paths")
    for name, rows in reports.items():
        save(pd.DataFrame(rows), out, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
