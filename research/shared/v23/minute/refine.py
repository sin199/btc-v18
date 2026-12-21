"""Score fixed V23 decisions against verified minute extrema near the lead boundary."""
import argparse
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

from collect import BASE, HERE, MINUTE, STEP, cohort

sys.path.insert(0, str(HERE.parent / "supervised"))
from core import CAL, D, END, EPS, archive

DELAYS = (15, 89, 90)


def require(check, message):
    if not check:
        raise ValueError(message)


def read(path):
    return pd.read_csv(path, float_precision="round_trip")


def first_minute(candles, reference):
    for r in candles.itertuples():
        upper = r.high >= reference * 1.0025 - EPS
        lower = r.low <= reference * .9975 + EPS
        if upper or lower:
            side = 2 if upper and lower else (1 if upper else -1)
            return int(r.t), side
    raise ValueError("first-touch parent has no minute touch")


def eligible(touch_time, width, side, bar_side, required):
    """Touch occurred somewhere in a half-open candle, with unknown intrabar order."""
    if touch_time + width <= required:
        return "too_early"
    if bar_side not in (side, 2):
        return "opposite"
    if touch_time < required:
        return "time_uncertain"
    return "both_sides" if bar_side == 2 else "same_side"


def minute_windows(prices, old):
    minutes = read(prices / "bars.csv")
    sources = read(prices / "sources.csv")
    keys = cohort()
    require(sorted(zip(sources.venue, sources.parent)) == keys, "minute source keys")
    good = sources[sources.status == "ok"]
    require(good.response_sha256.str.fullmatch("[0-9a-f]{64}").all(), "source digest")
    archive_sources = good[good.venue == "bn"]
    require(archive_sources.response_sha256.eq(archive_sources.official_sha256).all(), "archive provenance")
    groups = dict(tuple(minutes.groupby(["venue", "parent"])))
    require(set(groups) == set(zip(good.venue, good.parent)), "matching source and data keys")
    raw = {k: archive(k, END).set_index("t") for k in ("bn", "okx")}
    checked = {}
    for key in keys:
        venue, parent = key
        if key not in groups:
            checked[key] = ("missing", None)
            continue
        q = groups[key].sort_values("t")
        require(q.t.tolist() == list(range(parent, parent + STEP, MINUTE)), str(key))
        require((q.low.gt(0) & q.low.le(q[["open", "close"]].min(axis=1))
                 & q.high.ge(q[["open", "close"]].max(axis=1))).all(), f"invalid prices {key}")
        aggregate = (q.open.iat[0], q.high.max(), q.low.min(), q.close.iat[-1])
        expected = tuple(raw[venue].loc[parent + STEP, ["open", "high", "low", "close"]])
        checked[key] = ("verified", q) if aggregate == expected else ("ohlc_mismatch", None)
    output = []
    for r in old.itertuples(index=False):
        parent = int(r.t + (r.first25_bar - 1) * STEP) if r.first25_bar else None
        status, candles = checked.get((r.venue, parent), ("coarse_sufficient", None))
        side, stamp, width = r.first25_side, parent, STEP
        if status == "verified":
            close = raw[r.venue].at[r.t, "close"]
            stamp, side = first_minute(candles, close)
            width = MINUTE
            require(r.first25_side in (side, 2), "revised single-side touch")
        result = dict(venue=r.venue, calendar=r.calendar, rule=r.rule, i=r.i, t=r.t, side=r.side,
                      parent=parent, evidence=status, touch_open=stamp, touch_side=side, width_ms=width,
                      joint=r.joint, early=r.early, net=r.net)
        for delay in DELAYS:
            if delay == 90:
                state = "expired"
            elif r.side == 0:
                state = "flat"
            elif stamp is None:
                state = "untouched"
            else:
                state = eligible(stamp, width, r.side, side, r.t + (600 + delay) * 1000)
            uncertain = state in ("time_uncertain", "both_sides")
            result[f"state{delay}"] = state
            result[f"early{delay}"] = r.early and state == "same_side"
            result[f"joint{delay}"] = r.joint and state == "same_side"
            result[f"undecided{delay}"] = r.joint and uncertain
            result[f"jointUpper{delay}"] = result[f"joint{delay}"] or result[f"undecided{delay}"]
        output.append(result)
    return pd.DataFrame(output), checked


def report(rows, base):
    results = []
    for key, group in rows.groupby(["venue", "calendar", "rule"], sort=False):
        venue, calendar, rule = key
        for side in (0, 1, -1):
            sub = group if side == 0 else group[group.side == side]
            old = base[(base.venue == venue) & (base.calendar == calendar) &
                       (base.rule == rule) & (base.side == side)].iloc[0]
            result = dict(venue=venue, calendar=calendar, rule=rule, side=side, alerts=len(sub),
                          joint=int(sub.joint.sum()), net_per_alert=old.net_per_alert,
                          net_per_fill=old.net_per_fill, early_coarse_universe=old.early_lead15_universe)
            for delay in DELAYS:
                result[f"early{delay}_5m"] = int(old[f"early_lead{delay}"])
                result[f"early{delay}"] = int(sub[f"early{delay}"].sum())
                result[f"joint{delay}_5m"] = int(old[f"joint_lead{delay}"])
                result[f"joint{delay}"] = int(sub[f"joint{delay}"].sum())
                result[f"jointUpper{delay}"] = int(sub[f"jointUpper{delay}"].sum())
                require(result[f"joint{delay}"] >= result[f"joint{delay}_5m"], "confirmed leads cannot fall")
            results.append(result)
    return pd.DataFrame(results)


def paired(rows):
    days = np.arange(CAL // D, END // D)
    starts = np.random.default_rng(2301).integers(len(days), size=(10000, 13))
    sampled = ((starts[:, :, None] + np.arange(7)) % len(days)).reshape(10000, -1)[:, :len(days)]
    out = []
    for (venue, calendar), group in rows.groupby(["venue", "calendar"], sort=False):
        for delay in (15, 89):
            key = f"joint{delay}"
            a = group[group.rule == "V23"].set_index("i")[key].astype(int)
            b = group[group.rule == "hour"].set_index("i")[key].astype(int)
            require(a.index.equals(b.index), "unpaired clocks")
            delta = (a - b).rename("diff").to_frame().assign(n=1)
            daily = delta.groupby(delta.index // D).sum().reindex(days, fill_value=0)
            sims = daily.to_numpy()[sampled].sum(axis=1)
            lo, hi = np.quantile(sims[:, 0] / sims[:, 1], [.025, .975])
            out.append(dict(venue=venue, calendar=calendar, seconds=delay, difference=(a-b).mean(),
                            low=lo, high=hi))
    return pd.DataFrame(out)


def run(prices, out):
    require(not out.exists(), "use a fresh output path")
    subprocess.run(["sha256sum", "--quiet", "-c", "INPUTS.sha256"], cwd=HERE, check=True)
    old = read(BASE)
    rows, report_sources = minute_windows(prices, old)
    summary = report(rows, read(BASE.parent / "summary.csv"))
    out.mkdir(parents=True, exist_ok=False)
    rows.to_csv(out / "ledger.csv", index=False)
    summary.to_csv(out / "summary.csv", index=False)
    paired(rows).to_csv(out / "intervals.csv", index=False)
    pd.DataFrame((venue, parent, status) for (venue, parent), (status, _) in report_sources.items()).to_csv(
        out / "validated.csv", index=False, header=["venue", "parent", "status"])
    print(summary.query('calendar=="V23" and rule=="V23" and side==0').to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    run(args.prices, args.out)
