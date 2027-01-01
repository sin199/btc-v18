"""LC09. Separate dispatch, direction and cutoff effects on delivered forecasts."""
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from data import M, DAY, CUT, EPOCH, FUND, WAVES, quotes, bars, source, check, save
from events import observe

HERE = Path(__file__).resolve().parent
ARMS = {"A": ("A", "a"), "P": ("P", "p"), "J": ("J", "j"), "M": ("M", "j"),
        "S": ("A", "j"), "O": ("J", "a"), "D": ("J", "b"),
        "F": ("J", "-e"), "G": ("J", "e")}
PAIRS = ("J-O", "J-D", "J-F", "J-G", "S-A")


def locked(out):
    for line in (HERE/"LOCK.sha256").read_text().splitlines():
        digest, rel = line.split()
        check(hashlib.sha256((out / Path(rel).name).read_bytes()).hexdigest() == digest, rel)
    q = pd.read_csv(out/"calls.csv")
    check(q.t.diff().dropna().ge(5*M).all(), "spacing")
    check(len(q) == 12135 and q[["a","b","p","j","e"]].isin([-1, 1]).all().all(), "lock")
    for name in "APJM":
        check(q.loc[q[name] == 1, "t"].diff().dropna().ge(M*60).all(), "overlap")
    return q


def crossed(q):
    groups = []
    for name, (clock, side) in ARMS.items():
        used = q[q[clock] == 1]
        pred = -used.e if side == "-e" else used[side]
        groups.append(pd.DataFrame(dict(t=used.t, model=name, side=pred)))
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
    u["buffer"] = u.joint*u.groupby(["model", "t"])["first"].transform("min").ge(6).astype(int)
    u["month"] = pd.to_datetime(u.t, unit="ms", utc=True).dt.strftime("%Y-%m")
    fees = pd.read_csv(source(arc, FUND), float_precision="round_trip")
    check(fees.event_ms.is_monotonic_increasing and fees.event_ms.is_unique, "funding timestamps")
    pnl(u, fees.event_ms.to_numpy(), (fees.mark*fees.rate*100).to_numpy())
    return u.drop(columns=["strict_side", "usable_side"])


def metrics(u):
    return dict(n=len(u), hits=u.hit.sum(), accuracy=u.hit.mean(), both=u.both.sum(),
                fresh=u.fresh.sum(), inside=u.inside.sum(), ready=u.ready.sum(),
                ready_hits=(u.ready*u.hit).sum(), strict=u.strict.sum(),
                use=u.use.sum(), joint=u.joint.sum(), buffer=u.buffer.sum(),
                missing=u.gross.isna().sum(),
                events=u.events.sum(), gross=u.gross.mean(), funding=u.funding.mean(),
                net14=u.net14.mean(), net30=u.net30.mean())


def flags_for(w, u, name, lag):
    touch = w.touch.to_numpy()
    left, right = touch-(29+lag)*M, touch-(5+lag)*M
    times = u.t.to_numpy()
    i = np.searchsorted(times, left)
    j = np.searchsorted(times, right, side="right")
    check((j-i <= 1).all(), "ambiguous match")
    has = i < j
    row = u.iloc[i[has]]
    first = row.t.to_numpy()+lag*M
    same = row.side.to_numpy() == w.side.to_numpy()[has]
    latest = w.anchor.to_numpy()[has]
    status = np.full(len(w), "silent", dtype="U6")
    status[has] = np.where(~same, "wrong", np.where(first <= latest, "early", "late"))
    t = np.full(len(w), -1, dtype=np.int64)
    t[has] = row.t.to_numpy()
    priced = np.zeros(len(w), dtype=bool)
    at = first+row.entry_ms.to_numpy()
    priced[has] = ((row.entry.to_numpy() > 0) & (at <= latest) &
                   (at >= touch[has]-29*M) & (at <= touch[has]-5*M))
    joint = np.zeros(len(w), dtype=bool)
    joint[has] = row.joint.to_numpy() == 1
    return pd.DataFrame(dict(model=name, lag=lag, touch=touch, side=w.side.to_numpy(),
                             status=status, t=t, priced=priced, joint=joint))


def wave_tables(flags):
    waves, dual = [], []
    for name, group in flags.groupby("model"):
        for side in (0, 1, -1):
            rows = group if not side else group[group.side == side]
            fast, slow = [rows[rows.lag == d].set_index("touch") for d in (2, 5)]
            check(fast.index.equals(slow.index), "wave alignment")
            key = dict(model=name, side=side, waves=len(fast))
            for lag, part in ((2, fast), (5, slow)):
                counts = part.status.value_counts()
                waves.append(dict(model=name, lag=lag, side=side, waves=len(part),
                                  caught=counts.get("early", 0)+counts.get("late", 0),
                                  late=counts.get("late", 0), wrong=counts.get("wrong", 0),
                                  silent=counts.get("silent", 0)))
            nominal = (fast.t == slow.t) & fast.status.eq("early") & slow.status.eq("early")
            priced = nominal & fast.priced & slow.priced
            dual.append(dict(**key, nominal=nominal.sum(), priced=priced.sum(),
                             joint=(priced & fast.joint & slow.joint).sum()))
    return waves, dual


def switches(z):
    for pair in PAIRS:
        a, b = pair.split("-")
        for lag in (2, 5):
            new, old = [z[(z.lag == lag) & (z.model == m)].set_index("t") for m in (a, b)]
            check(new.index.equals(old.index), "not paired")
            n, o = new.hit.eq(1), old.hit.eq(1)
            yield dict(contrast=pair, lag=lag, n=len(new), flip=(new.side != old.side).sum(),
                       both_right=(n & o).sum(), fixed=(n & ~o).sum(),
                       spoiled=(~n & o).sum(), both_wrong=(~n & ~o).sum())


def overlap(z):
    for other in ("A", "P", "M"):
        for lag in (2, 5):
            x, y = [z[(z.lag == lag) & (z.model == m)] for m in ("J", other)]
            for rows, opp in ((x, y), (y, x)):
                common = rows.t.isin(opp.t)
                for subset, part in (("shared", rows[common]), ("only", rows[~common])):
                    yield dict(contrast="J-"+other, lag=lag, model=rows.model.iloc[0],
                               subset=subset, **metrics(part))


def intervals(paths, flags):
    days = (CUT[-1]-CUT[4])//DAY
    check(days == 730, "calendar")
    starts = np.random.default_rng(2409).integers(days, size=(10000, 105))

    def draws(daily):
        sums = np.r_[0, np.cumsum(np.r_[daily, daily[:6]])]
        a, b = starts[:, :-1], starts[:, -1]
        return (sums[a+7]-sums[a]).sum(axis=1)+sums[b+2]-sums[b]

    for lag in (2, 5):
        for metric in (("hit", "use", "early", "joint", "buffer") if lag == 2 else
                       ("hit", "use", "early")):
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
            for label in ("J", "J-A", "J-P", "P-A", "M-J", *PAIRS):
                new, _, ref = label.partition("-")
                diff = rates[new]-rates[ref] if ref else rates[new]
                draws_valid = diff[1:][np.isfinite(diff[1:])]
                lo, hi = np.quantile(draws_valid, [.025, .975])
                yield dict(lag=lag, metric=metric, contrast=label, estimate=diff[0],
                           lo=lo, hi=hi, empty=len(starts)-len(draws_valid))


def report(z, w):
    full, recent, monthly, flags = [], [], [], []
    months = pd.date_range("2024-12", periods=24, freq="MS").strftime("%Y-%m")
    for (name, d), u in z.groupby(["model", "lag"]):
        check(u.t.is_monotonic_increasing and u.t.is_unique, "order")
        flags.append(flags_for(w, u, name, d))
        key = dict(model=name, lag=d)
        for side in (0, 1, -1):
            v = u if not side else u[u.side == side]
            full.append(dict(**key, side=side, **metrics(v)))
            recent.append(dict(**key, side=side, **metrics(v[v.t >= CUT[10]])))
        for month in months:
            v = u[u.month == month]
            monthly.append(dict(**key, month=month, longs=(v.side == 1).sum(), **metrics(v)))
    flags = pd.concat(flags, ignore_index=True)
    waves, dual = wave_tables(flags)
    return dict(summary=full, recent=recent, month=monthly, waves=waves, dual=dual,
                intervals=list(intervals(z, flags)), switch=list(switches(z)),
                overlap=list(overlap(z)))


def main(folder, arc, out):
    q = locked(out)
    z = reprice(q, folder, arc)
    w = pd.read_csv(source(arc, WAVES))
    w = w[(w.touch >= CUT[4]) & (w.touch < CUT[-1])]
    check(len(w) == 10314 and w.touch.is_unique and w.touch.is_monotonic_increasing, "waves")
    tables = report(z, w)
    save(z, out, "paths")
    for name, rows in tables.items():
        save(pd.DataFrame(rows), out, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
