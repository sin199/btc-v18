"""Score LC07 on the locked A clock, including stale and crossed alerts."""
from fractions import Fraction
from math import comb
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from data import M, DAY, CUT, EPOCH, FUND, WAVES, quotes, bars, source, check, save
from events import observe

HERE = Path(__file__).resolve().parent
ARMS = "ADFGUVSPNJR"


def locked(out):
    for line in (HERE/"LOCK.sha256").read_text().splitlines():
        digest, rel = line.split()
        check(hashlib.sha256((out / Path(rel).name).read_bytes()).hexdigest() == digest, rel)
    q = pd.read_csv(out/"calls.csv")
    check(q.t.diff().dropna().ge(M*60).all(), "spacing")
    check(len(q) == 497 and q[list(ARMS)].isin([-1, 1]).all().all(), "lock")
    return q


def crossed(q):
    return q.melt(id_vars="t", value_vars=list(ARMS), var_name="model", value_name="side")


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
    observed = pd.concat([observe(q, d, tape, market) for d in (2, 5)], ignore_index=True)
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
    n = (CUT[-1]-CUT[6])//DAY
    check(n == 548, "test days")
    starts = np.random.default_rng(2407).integers(n, size=(10000, 79))

    def draws(daily):
        sums = np.r_[0, np.cumsum(np.r_[daily, daily[:6]])]
        a, b = starts[:, :-1], starts[:, -1]
        return (sums[a+7]-sums[a]).sum(axis=1)+sums[b+2]-sums[b]

    for d, u in z.groupby("lag"):
        for metric in ("hit", "use"):
            rate = {}
            for name in ARMS:
                v = u.loc[u.model == name]
                day = (v.t-CUT[6])//DAY
                den = draws(np.bincount(day, minlength=n))
                num = draws(np.bincount(day, weights=v[metric], minlength=n))
                result = np.divide(num, den, out=np.full(len(den), np.nan), where=den > 0)
                rate[name] = np.r_[v[metric].mean(), result]
            for name in ARMS:
                diff = rate["N"] if name == "N" else rate["N"] - rate[name]
                sample = diff[1:][np.isfinite(diff[1:])]
                lo, hi = np.quantile(sample, [.025,.975])
                yield dict(lag=d, metric=metric, contrast="N" if name == "N" else "N-"+name,
                           estimate=diff[0], lo=lo, hi=hi, empty=len(starts)-len(sample))


def changes(z):
    for lag, rows in z.groupby("lag"):
        side = rows.pivot(index="t", columns="model", values="side")
        for metric in ("hit", "use"):
            x = rows.pivot(index="t", columns="model", values=metric)
            for contrast in ("N-A", "P-A", "J-A", "R-A", "N-P", "N-S"):
                right, left = contrast.split("-")
                diff = x[right]-x[left]
                flipped = side[right] != side[left]
                check((diff[~flipped] == 0).all(), "change without flipping")
                for sign in (0, 1, -1):
                    subset = (side.A == sign) if sign else side.A.notna()
                    v = diff[subset]
                    yield dict(lag=lag, metric=metric, contrast=contrast, original=sign,
                               n=len(v), flips=flipped[subset].sum(), gained=(v > 0).sum(),
                               lost=(v < 0).sum(), net=v.sum())


def permutation(groups):
    """Exact upper tail. Each coefficient counts selections of that many corrections."""
    ways = [1]
    expected = Fraction(0)
    for n, good, k in groups:
        check(0 <= good <= n and n and 0 <= k <= n, "conditional group")
        expected += Fraction(good*k, n)
        options = [comb(good, j)*comb(n-good, k-j) for j in range(k+1)]
        check(sum(options) == comb(n, k), "bad selection total")
        updated = [0]*(len(ways)+k)
        for i, a in enumerate(ways):
            for j, b in enumerate(options):
                updated[i+j] += a*b
        ways = updated
    return expected, ways


def conditional(q, paths):
    keys = ["block", "D", "U", "V", "G"]
    short = q[q.A == -1].set_index("t")
    for d, rows in paths[paths.model == "A"].groupby("lag"):
        truth = rows.set_index("t").actual.reindex(short.index)
        check(len(short) == 359 and truth.notna().all(), "short observations")
        for model in ("N", "P"):
            x = short.assign(flip=(short[model] == 1), correctable=(truth == 1))
            strata = x.groupby(keys).agg(n=("flip", "size"), good=("correctable", "sum"),
                                         k=("flip", "sum"))
            dist = [tuple(map(int, row)) for row in strata.itertuples(index=False, name=None)]
            expected, ways = permutation(dist)
            corrected = int((x.flip & x.correctable).sum())
            check(ways[corrected] > 0, "impossible conditional result")
            p = Fraction(sum(ways[corrected:]), sum(ways))
            mixed = strata[(strata.k > 0) & (strata.k < strata.n)]
            yield dict(model=model, lag=d, n=len(x), groups=len(strata),
                       mixed_n=mixed.n.sum(), mixed_flips=mixed.k.sum(), flips=x.flip.sum(),
                       corrected=corrected, expected=float(expected), tail=float(p))


def report(z, w):
    full, recent, monthly, missed = [], [], [], []
    months = pd.date_range("2025-06", periods=18, freq="MS").strftime("%Y-%m")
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
                intervals=list(estimates(z)), flips=list(changes(z)))


def main(folder, arc, out):
    q = locked(out)
    z = reprice(q, folder, arc)
    w = pd.read_csv(source(arc, WAVES))
    w = w[(w.touch >= CUT[6]) & (w.touch < CUT[-1])]
    check(len(w) > 0 and w.touch.is_unique and w.touch.is_monotonic_increasing, "wave set")
    tables = report(z, w)
    tables["conditional"] = list(conditional(q, z))
    save(z, out, "paths")
    for name, rows in tables.items():
        save(pd.DataFrame(rows), out, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
