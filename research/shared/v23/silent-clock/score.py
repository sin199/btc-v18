"""LC08 paired-day inference, receipt paths and wave-level exclusion accounting."""
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from data import M, DAY, CUT, EPOCH, FUND, WAVES, quotes, bars, source, check, save
from events import observe

HERE = Path(__file__).resolve().parent
ARMS = "AECDFG"


def locked(out):
    for line in (HERE/"LOCK.sha256").read_text().splitlines():
        digest, rel = line.split()
        check(hashlib.sha256((out / Path(rel).name).read_bytes()).hexdigest() == digest, rel)
    q = pd.read_csv(out/"calls.csv")
    check(q.t.diff().dropna().ge(5*M).all(), "spacing")
    check(len(q) == 42390 and q[["a","b","e"]].isin([-1, 1]).all().all(), "lock")
    for name in "AEC":
        check(q.loc[q[name] == 1, "t"].diff().dropna().ge(M*60).all(), "overlap")
    return q


def crossed(q):
    groups = []
    for name in ARMS:
        fire = name if name in "AE" else "C"
        side = {"D": q.b, "F": -q.e, "G": q.e}.get(name, q.a)
        used = q[fire] == 1
        groups.append(pd.DataFrame(dict(t=q.t[used], model=name, side=side[used])))
    return pd.concat(groups, ignore_index=True)


def pnl(u, times, carry):
    first = u.t + M*u.lag + u.entry_ms
    last = u.t + M*(u.lag+30) + u.exit_ms
    i = np.searchsorted(times, first, side="right")
    j = np.searchsorted(times, last, side="right")
    ok = (u.entry > 0) & (u.exit > 0)
    unit = u.side*10000/u.entry.where(ok)
    u["gross"] = unit*(u.exit-u.entry)
    u["events"] = np.where(ok, j-i, 0)
    amounts = np.array([carry[a:b].sum() for a, b in zip(i, j)])
    u["funding"] = unit*amounts
    for cost in (14, 30):
        u[f"net{cost}"] = u.gross-u.funding-cost


def reprice(q, directory, arc):
    perp = bars(directory, "perp")
    market = quotes(arc, perp)
    tape = perp[(CUT[0]-EPOCH)//M-1:]
    selection = crossed(q)
    sent = q[q.t.isin(selection.t)]
    observed = pd.concat([observe(sent, d, tape, market) for d in (2, 5)], ignore_index=True)
    u = selection.merge(observed, on="t", how="left")
    check(len(u) == 2*len(selection) and not u.duplicated(["model","t","lag"]).any(), "pair")
    for name, v in (("hit", u.actual), ("strict", u.strict_side), ("use", u.usable_side)):
        u[name] = (u.side == v).astype(int)
    u[["both", "joint"]] = u.groupby(["model", "t"])[["hit", "use"]].transform("min")
    u["month"] = pd.to_datetime(u.t, unit="ms", utc=True).dt.strftime("%Y-%m")
    fees = pd.read_csv(source(arc, FUND), float_precision="round_trip")
    check(fees.event_ms.is_monotonic_increasing and fees.event_ms.is_unique, "funding timestamps")
    pnl(u, fees.event_ms.to_numpy(), (fees.mark*fees.rate*100).to_numpy())
    return u.drop(columns=["strict_side", "usable_side"])


def metrics(u):
    return dict(n=len(u), hits=u.hit.sum(), accuracy=u.hit.mean(), both=u.both.sum(),
                fresh=u.fresh.sum(), inside=u.inside.sum(), ready=u.ready.sum(),
                ready_hits=(u.ready*u.hit).sum(), strict=u.strict.sum(),
                use=u.use.sum(), joint=u.joint.sum(), missing=u.gross.isna().sum(),
                events=u.events.sum(), gross=u.gross.mean(), funding=u.funding.mean(),
                net14=u.net14.mean(), net30=u.net30.mean())


def flags_for(q, w, selected, name, lag):
    """Attribute one and only one status to each original wave, in time order."""
    touch = w.touch.to_numpy()
    left, right = touch-(29+lag)*M, touch-(5+lag)*M

    def bounds(values):
        return np.searchsorted(values, left), np.searchsorted(values, right, side="right")

    a, b = bounds(q.t.to_numpy())
    gate = q.old if name in "AE" else q.new
    passes = q[gate == 1]
    c, d = bounds(passes.t.to_numpy())
    i, j = bounds(selected.t.to_numpy())
    check((j-i <= 1).all() and ((i < j) <= (c < d)).all(), "ambiguous coverage")
    present = i < j
    receipt = np.zeros(len(w), dtype=np.int64)
    direction = np.zeros(len(w), dtype=int)
    receipt[present] = selected.t.to_numpy()[i[present]]+lag*M
    direction[present] = selected.side.to_numpy()[i[present]]
    status = np.select([~present, direction != w.side, receipt > w.anchor],
                       ["silent", "wrong", "late"], default="early")
    reason = np.select([present, a == b, c == d], ["none", "structure", "score"],
                       default="cooldown")
    if name == "A":
        denied = reason == "cooldown"
        first = passes.t.to_numpy()[c[denied]]
        occupants = q[q.K == 1]
        pos = np.searchsorted(occupants.t, first, side="right")-1
        # At the test boundary a warm-up K was not an issued test signal.
        sent = np.r_[occupants.A.to_numpy(), 0][pos]
        elapsed = first-np.r_[occupants.t.to_numpy(), 0][pos]
        check(((pos < 0) | ((elapsed > 0) & (elapsed < 60*M))).all(), "invalid suppression")
        reason[denied] = np.where(sent == 1, "cooldown", "hidden")
    return pd.DataFrame(dict(model=name, lag=lag, touch=touch, side=w.side.to_numpy(),
                             anchor=w.anchor.to_numpy(), receipt=receipt, status=status,
                             reason=reason))


def wave_tables(flags):
    waves, funnel, changes = [], [], []
    for (name, d), rows in flags.groupby(["model", "lag"]):
        for side in (0, 1, -1):
            g = rows if not side else rows[rows.side == side]
            key = dict(model=name, lag=d, side=side, waves=len(g))
            reasons = g.reason.value_counts()
            outcomes = g.status.value_counts()
            split = {k: reasons.get(k, 0) for k in ("structure", "score", "hidden", "cooldown")}
            counts = {k: outcomes.get(k, 0) for k in ("wrong", "late", "early")}
            check(sum(split.values())+sum(counts.values()) == len(g), "funnel")
            waves.append(dict(**key, caught=counts["early"]+counts["late"], late=counts["late"],
                              wrong=counts["wrong"], silent=sum(split.values())))
            funnel.append(dict(**key, **split, **counts))
    early = flags.assign(ok=flags.status == "early").pivot(
        index=["lag", "touch", "side"], columns="model", values="ok").reset_index()
    for contrast in ("C-A", "C-E", "E-A"):
        new, old = contrast.split("-")
        for d, rows in early.groupby("lag"):
            for side in (0, 1, -1):
                g = rows if not side else rows[rows.side == side]
                gained, lost = (g[new] & ~g[old]).sum(), (~g[new] & g[old]).sum()
                changes.append(dict(contrast=contrast, lag=d, side=side,
                                    retained=(g[new] & g[old]).sum(),
                                    gained=gained, lost=lost, net=gained-lost))
    return dict(waves=waves, funnel=funnel, transitions=changes)


def intervals(paths, flags):
    days = (CUT[-1]-CUT[4])//DAY
    check(days == 730, "calendar")
    starts = np.random.default_rng(2408).integers(days, size=(10000, 105))

    def draws(daily):
        sums = np.r_[0, np.cumsum(np.r_[daily, daily[:6]])]
        a, b = starts[:, :-1], starts[:, -1]
        return (sums[a+7]-sums[a]).sum(axis=1)+sums[b+2]-sums[b]

    for lag in (2, 5):
        for metric in ("hit", "use", "early"):
            table, clock = (flags, "touch") if metric == "early" else (paths, "t")
            rates = {}
            for name in ARMS:
                u = table[(table.model == name) & (table.lag == lag)]
                day = (u[clock]-CUT[4])//DAY
                value = u.status.eq("early") if metric == "early" else u[metric]
                den = draws(np.bincount(day, minlength=days))
                num = draws(np.bincount(day, weights=value, minlength=days))
                rates[name] = np.r_[value.mean(),
                                   np.divide(num, den, out=np.full(len(den), np.nan), where=den > 0)]
            for label in ("C", "C-A", "C-E", "E-A", "C-D", "C-F", "C-G"):
                new, _, ref = label.partition("-")
                diff = rates[new]-rates[ref] if ref else rates[new]
                draws_valid = diff[1:][np.isfinite(diff[1:])]
                lo, hi = np.quantile(draws_valid, [.025, .975])
                yield dict(lag=lag, metric=metric, contrast=label, estimate=diff[0],
                           lo=lo, hi=hi, empty=len(starts)-len(draws_valid))


def report(q, z, w):
    full, recent, monthly, flags = [], [], [], []
    months = pd.date_range("2024-12", periods=24, freq="MS").strftime("%Y-%m")
    for (name, d), u in z.groupby(["model", "lag"]):
        check(u.t.is_monotonic_increasing and u.t.is_unique, "order")
        flags.append(flags_for(q, w, u, name, d))
        key = dict(model=name, lag=d)
        for side in (0, 1, -1):
            v = u if not side else u[u.side == side]
            full.append(dict(**key, side=side, **metrics(v)))
            recent.append(dict(**key, side=side, **metrics(v[v.t >= CUT[10]])))
        for month in months:
            v = u[u.month == month]
            monthly.append(dict(**key, month=month, longs=(v.side == 1).sum(), **metrics(v)))
    flags = pd.concat(flags, ignore_index=True)
    return dict(summary=full, recent=recent, month=monthly, wave_flags=flags,
                intervals=list(intervals(z, flags)), **wave_tables(flags))


def main(folder, arc, out):
    q = locked(out)
    z = reprice(q, folder, arc)
    w = pd.read_csv(source(arc, WAVES))
    w = w[(w.touch >= CUT[4]) & (w.touch < CUT[-1])]
    check(len(w) == 10314 and w.touch.is_unique and w.touch.is_monotonic_increasing, "waves")
    tables = report(q, z, w)
    save(z, out, "paths")
    for name, rows in tables.items():
        save(pd.DataFrame(rows), out, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
