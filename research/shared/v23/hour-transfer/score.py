"""LC11. Price each unique decision once per lag. No selection using future prices."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import CUT, DAY, EPOCH, FUND, WAVES, M, source, bars, quotes, check, save
from events import observe
from paper_metrics import auc
from transfer import HERE, verify, probability

LAGS = (2, 5)
SIDES = (0, 1, -1)
MONTHS = pd.date_range("2024-12", "2026-12", freq="MS", inclusive="left", tz="UTC")
FIELDS = "t lag entry exit entry_ms exit_ms fresh first touch actual strict_side gross_long events funding_long"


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


def paths(lock, folder, arc):
    perp = bars(folder, "perp")
    tape = perp[(CUT[0]-EPOCH)//M-1:]
    market = quotes(arc, perp)
    # Disable the old box condition for all clocks. Use strict_side only.
    q = pd.DataFrame(dict(t=np.unique(lock.t), H=10**12, L=0))
    obs = pd.concat([observe(q, d, tape, market) for d in LAGS], ignore_index=True)
    fees = pd.read_csv(source(arc, FUND), float_precision="round_trip")
    check((np.diff(fees.event_ms) > 0).all() and fees[["mark", "rate"]].notna().all().all(),
          "invalid settlements")
    obs["side"] = 1
    # Quotes are integer cents. Positive funding is a cost to a long.
    pnl(obs, fees.event_ms.to_numpy(), (fees.mark*fees.rate*100).to_numpy())
    renamed = obs.rename(columns={"gross": "gross_long", "funding": "funding_long"})
    return renamed[FIELDS.split()]


def coverage(times, prediction, d, wave):
    touch = wave.touch.to_numpy()
    left = np.searchsorted(times, touch-(29+d)*M)
    right = np.searchsorted(times, touch-(5+d)*M, side="right")
    check(((right-left) <= 1).all(), "non-unique match")
    sent = left < right
    correct = np.zeros(len(touch), dtype=bool)
    timely = np.zeros_like(correct)
    correct[sent] = prediction[left[sent]] == wave.side.to_numpy()[sent]
    timely[sent] = times[left[sent]]+d*M <= wave.anchor.to_numpy()[sent]
    for side in SIDES:
        q = wave.side.to_numpy() == side if side else np.ones_like(sent)
        yield dict(side=side, waves=q.sum(), early=(q & correct & timely).sum(),
                   late=(q & correct & ~timely).sum(), wrong=(q & sent & ~correct).sum(),
                   silent=(q & ~sent).sum())


def count(q, prediction, mask):
    x = prediction[mask]
    hits = (x == q["actual"][mask]).sum()
    valid = np.isfinite(q["gross_long"][mask])
    take = x[valid]
    gross = (q["gross_long"][mask][valid]*take).mean() if len(take) else np.nan
    carry = (q["funding_long"][mask][valid]*take).mean() if len(take) else np.nan
    return dict(n=len(x), hits=hits, accuracy=hits/len(x) if len(x) else np.nan,
                fresh=q["fresh"][mask].sum(), strict=(x == q["strict_side"][mask]).sum(),
                missing=len(x)-len(take), events=q["events"][mask].sum(), gross=gross,
                funding=carry, net14=gross-carry-14, net30=gross-carry-30)


def audit(lock, obs, prob, wave):
    result = {k: [] for k in ["summary", "monthly", "recent", "age", "ranking", "waves", "switch"]}
    for pool, clock in lock.groupby("pool", sort=False):
        times = clock.t.to_numpy()
        check((np.diff(times) >= 60*M).all(), pool+" cooldown")
        whole = np.ones(len(times), dtype=bool)
        months = pd.to_datetime(times, unit="ms", utc=True).strftime("%Y-%m").to_numpy()
        recent = times >= CUT[10]
        age = times-clock.hour.to_numpy()
        score = prob.loc[clock.hour]
        for lag in LAGS:
            raw = obs.loc[obs.lag == lag].set_index("t", verify_integrity=True).loc[times]
            q = {col: raw[col].to_numpy() for col in raw}
            actual = q["actual"]
            p_hit = clock.P.to_numpy() == actual
            for arm in ("OPRQDELV" if pool in "JX" else "OPRQDEL"):
                base = dict(pool=pool, arm=arm, lag=lag)
                pred = clock[arm].to_numpy()
                for side in SIDES:
                    take = pred == side if side else whole
                    result["summary"].append(dict(**base, side=side, **count(q, pred, take)))
                    result["recent"].append(dict(**base, side=side, **count(q, pred, take & recent)))
                for month in MONTHS.strftime("%Y-%m"):
                    mask = months == month
                    result["monthly"].append(dict(**base, month=month, longs=(mask & (pred > 0)).sum(),
                                                  **count(q, pred, mask)))
                if pool in "JX" and arm in "OP":
                    for band, mask in (("0-25", age < 30*M), ("30-55", age >= 30*M)):
                        result["age"].append(dict(**base, minutes=band, **count(q, pred, mask)))
                if arm in score.columns:
                    valid = actual != 0
                    rank = auc(actual[valid] > 0, score[arm].to_numpy()[valid])
                    result["ranking"].append(dict(**base, n=valid.sum(), excluded=(~valid).sum(), auc=rank))
                if arm in "ORQDEL":
                    old_hit = pred == actual
                    result["switch"].append(dict(**base, n=len(pred), flip=(pred != clock.P.to_numpy()).sum(),
                                                 fixed=(p_hit & ~old_hit).sum(), spoiled=(old_hit & ~p_hit).sum()))
                for row in coverage(times, pred, lag, wave):
                    result["waves"].append(dict(**base, **row))
    return result


def intervals(lock, obs):
    days = (CUT[-1]-CUT[4])//DAY
    check(days == 730, "calendar")
    starts = np.random.default_rng(2411).integers(days, size=(10000, 105))

    def totals(daily):
        sums = np.r_[0, np.cumsum(np.r_[daily, daily[:6]])]
        a, b = starts[:, :-1], starts[:, -1]
        sims = (sums[a+7]-sums[a]).sum(axis=1)+sums[b+2]-sums[b]
        return np.r_[daily.sum(), sims]

    for d in LAGS:
        rates = {}
        for pool, g in lock.groupby("pool"):
            actual = obs.loc[obs.lag == d].set_index("t").loc[g.t, "actual"].to_numpy()
            day = (g.t.to_numpy()-CUT[4])//DAY
            denominator = totals(np.bincount(day, minlength=days))
            for arm in "PORQDL":
                hit = g[arm].to_numpy() == actual
                num = totals(np.bincount(day[hit], minlength=days))
                rates[pool, arm] = np.divide(num, denominator, where=denominator > 0,
                                             out=np.full(len(num), np.nan))
        for pool in "JXHK":
            other = {"P-"+a: rates[pool, a] for a in "ORQDL"}
            if pool == "K":
                other["P-H"] = rates["H", "P"]
            for contrast, reference in {"P": 0, **other}.items():
                r = rates[pool, "P"]-reference
                valid = r[1:][np.isfinite(r[1:])]
                lo, hi = np.quantile(valid, [.025, .975]) if len(valid) else (np.nan, np.nan)
                yield dict(pool=pool, lag=d, contrast=contrast, estimate=r[0], lo=lo, hi=hi,
                           empty=len(starts)-len(valid))


def main(folder, arc, paper, out):
    verify(HERE, "INPUT.sha256")
    verify(paper, "PAPER.sha256")
    check(out.name == "out", "expected out directory")
    verify(out.parent, "LOCK.sha256")
    lock = pd.read_csv(out/"locked.csv")
    prob, _ = probability(paper)
    obs = paths(lock, folder, arc)
    wave = pd.read_csv(source(arc, WAVES))
    wave = wave[(wave.touch >= CUT[4]) & (wave.touch < CUT[-1])]
    check(len(wave) == 10314 and np.diff(wave.touch).min() >= 60*M, "waves")
    save(obs, out, "quotes")
    for name, rows in audit(lock, obs, prob, wave).items():
        save(pd.DataFrame(rows), out, name)
    save(pd.DataFrame(intervals(lock, obs)), out, "intervals")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
