"""Score LC05 issued calls as-is, including stale and crossed alerts."""
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from data import M, DAY, CUT, EPOCH, FUND, WAVES, quotes, bars, source, check, save
from events import observe

HERE = Path(__file__).resolve().parent
ARMS = "ABDEFG"


def locked(out):
    for line in (HERE/"LOCK.sha256").read_text().splitlines():
        digest, rel = line.split()
        check(hashlib.sha256((out / Path(rel).name).read_bytes()).hexdigest() == digest, rel)
    q = pd.read_csv(out/"calls.csv")
    check(q.t.diff().dropna().ge(M*60).all(), "spacing")
    check(q[["a","b","e"]].isin([-1, 1]).all().all() and
          q[["A","B"]].isin([0, 1]).all().all(), "lock")
    return q


def crossed(q):
    rows = []
    for name, gate, direction in (("A","A",q.a), ("B","B",q.b), ("D","A",q.b),
                                  ("E","B",q.a), ("F","A",-q.e), ("G","A",q.e)):
        keep = q[gate] == 1
        rows.append(pd.DataFrame(dict(model=name, t=q.t[keep], side=direction[keep])))
    return pd.concat(rows, ignore_index=True)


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
    sent = q[q.A.eq(1) | q.B.eq(1)]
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


def waves(u, w, d):
    receipt = u.t.to_numpy()+d*M
    touch = w.touch.to_numpy()
    left = np.searchsorted(receipt, touch-29*M)
    present = left < np.searchsorted(receipt, touch-5*M, side="right")
    idx = left[present]
    same = u.side.to_numpy()[idx] == w.side.to_numpy()[present]
    late = receipt[idx] > w.anchor.to_numpy()[present]
    return dict(waves=len(w), caught=same.sum(), late=(same & late).sum(),
                wrong=(~same).sum(), silent=(~present).sum())


def estimates(z):
    n = (CUT[-1]-CUT[4])//DAY
    check(n == 730, "test days")
    starts = np.random.default_rng(2405).integers(n, size=(10000, 105))

    def draws(daily):
        sums = np.r_[0, np.cumsum(np.r_[daily, daily[:6]])]
        a, b = starts[:, :-1], starts[:, -1]
        return (sums[a+7]-sums[a]).sum(axis=1)+sums[b+2]-sums[b]

    for d, u in z.groupby("lag"):
        for metric in ("hit", "use"):
            rate = {}
            for name in ARMS:
                v = u.loc[u.model == name]
                day = (v.t-CUT[4])//DAY
                den = draws(np.bincount(day, minlength=n))
                num = draws(np.bincount(day, weights=v[metric], minlength=n))
                result = np.divide(num, den, out=np.full(len(den), np.nan), where=den > 0)
                rate[name] = np.r_[v[metric].mean(), result]
            for name in ARMS:
                diff = rate["A"] if name == "A" else rate["A"] - rate[name]
                sample = diff[1:][np.isfinite(diff[1:])]
                lo, hi = np.quantile(sample, [.025,.975])
                yield dict(lag=d, metric=metric, contrast="A" if name == "A" else "A-"+name,
                           estimate=diff[0], lo=lo, hi=hi, empty=len(starts)-len(sample))


def explain(z):
    for d, rows in z.groupby("lag"):
        for metric in ("hit", "use"):
            m = rows.groupby("model")[metric].mean()
            total = m.A-m.B
            for via in ("D", "E"):
                # D uses B's side on A's clock. E uses A's side on B's clock.
                earlier, later = ("D", "A") if via == "D" else ("B", "E")
                a = rows.loc[rows.model == earlier].set_index("t").sort_index()
                b = rows.loc[rows.model == later].set_index("t").sort_index()
                check(a.index.equals(b.index), "clock mismatch")
                delta = b[metric]-a[metric]
                check((delta[a.side == b.side] == 0).all(), "change without side switch")
                timing = m.D-m.B if via == "D" else m.A-m.E
                check(abs(timing+delta.mean()-total) < 1e-12, "attribution")
                yield dict(lag=d, metric=metric, via=via, n=len(a), flips=(a.side != b.side).sum(),
                           gained=(delta > 0).sum(), lost=(delta < 0).sum(),
                           direction=delta.mean(), timing=timing, total=total)


def report(z, w):
    full, recent, monthly, missed = [], [], [], []
    months = pd.date_range("2024-12", periods=24, freq="MS").strftime("%Y-%m")
    for (name, d), u in z.groupby(["model", "lag"]):
        check(u.t.is_monotonic_increasing and u.t.is_unique, "order")
        key = dict(model=name, lag=d)
        for side in (0, 1, -1):
            v = u if not side else u[u.side == side]
            events = w if not side else w[w.side == side]
            full.append(dict(**key, side=side, **metrics(v)))
            recent.append(dict(**key, side=side, **metrics(v[v.t >= CUT[10]])))
            missed.append(dict(**key, side=side, **waves(u, events, d)))
        for month in months:
            v = u[u.month == month]
            monthly.append(dict(**key, month=month, longs=(v.side == 1).sum(), **metrics(v)))
    return dict(summary=full, recent=recent, month=monthly, waves=missed,
                intervals=list(estimates(z)), attribution=list(explain(z)))


def main(folder, arc, out):
    z = reprice(locked(out), folder, arc)
    w = pd.read_csv(source(arc, WAVES))
    w = w[(w.touch >= CUT[4]) & (w.touch < CUT[-1])]
    check(len(w) == 10314 and w.touch.is_unique, "wave set")
    tables = report(z, w)
    save(z, out, "paths")
    for name, rows in tables.items():
        save(pd.DataFrame(rows), out, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
