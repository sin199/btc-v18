"""V23 fixed-calendar direction and lead-time diagnostics on the frozen archive."""
import argparse
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "supervised"))
from core import CAL, D, END, EPS, H, START, STEP, SYMBOL, archive, baseline, select
from labels import outcomes
from predict import load, score_rows

sys.path.insert(0, str(HERE.parent))
from engine import FEES, STRESS, fees_with_funding, funding_cache, read_market

RULES = ("V23", "hour", "long", "short")
DELAYS = (15, 89, 90)
SEED = 2301


def require(valid, message):
    if not valid:
        raise ValueError(message)


def first_touch(bars):
    """Return first 25 bp touch from T, with 2 marking unknowable intrabar order."""
    close = bars.close.to_numpy()
    high, low = bars.high.to_numpy(), bars.low.to_numpy()
    n = len(bars) - H
    anchor = close[:n]
    step = np.zeros(n, dtype=int)
    side = np.zeros(n, dtype=int)
    for j in range(1, H + 1):
        above = high[j:j + n] >= anchor * 1.0025 - EPS
        below = low[j:j + n] <= anchor * .9975 + EPS
        new = (step == 0) & (above | below)
        step[new] = j
        side[new] = np.where(above[new] & below[new], 2, np.where(above[new], 1, -1))
    return step, side


def lead_reason(step, touch, expected, delay):
    if delay >= 90:
        return "expired"
    if not step:
        return "untouched"
    if step * 300 <= delay + 600:
        return "too_early"
    if (step - 1) * 300 < delay + 600:
        return "time_uncertain"
    if touch == 2:
        return "both_sides"
    return "same_side" if touch == expected else "opposite"


def cardinality(venue, time_index, y, touches):
    object_rows = []
    step, side = touches
    for day in range(CAL // D, END // D):
        indices = time_index[time_index // D == day]
        stamp = pd.Timestamp(START + day * D * STEP, unit="ms", tz="UTC")
        for direction in (1, -1):
            early = indices[y["direction"][indices] == direction]
            row = dict(venue=venue, utc_day=str(stamp.date()), side=direction, early=len(early))
            for delay in DELAYS:
                row[f"early_lead{delay}"] = sum(
                    lead_reason(step[i], side[i], direction, delay) == "same_side" for i in early
                )
            object_rows.append(row)
    return object_rows


def evaluate(venue, published):
    bars = archive(venue, END)
    market, rates = read_market(venue)
    np.testing.assert_array_equal(bars.values, market[bars.columns].values)
    funding = funding_cache(market, rates)
    weights = load(venue)
    indices = np.arange(CAL, END - H)
    times = bars.t.to_numpy()[indices]
    require(weights["last_selection_T"] + H * STEP < times[0], "calibration reaches evaluation")
    scores, _, _ = score_rows(weights, bars, CAL, END - H)
    trend_scores = baseline(bars)[indices]
    ratios = scores / np.asarray(weights["cuts"])
    sides = {
        "V23": np.sign(ratios[:, 0] - ratios[:, 1]).astype(int),
        "hour": np.sign(trend_scores[:, 0] - trend_scores[:, 1]).astype(int),
    }
    calendars = {
        "V23": select(scores, weights["cuts"], times)[0],
        "hour": select(trend_scores, weights["baseline_cuts"], times)[0],
    }
    for name, sent in calendars.items():
        old = published[(published.venue == venue) & (published.method == name)]
        np.testing.assert_array_equal(np.c_[indices[sent != 0], sent[sent != 0]], old[["i", "side"]])

    target = outcomes(bars)
    steps, touch_sides = first_touch(bars)
    rows = []
    for calendar, picks in calendars.items():
        for j in np.flatnonzero(picks):
            i, t = int(indices[j]), int(times[j])
            day = str(pd.Timestamp(t - STEP, unit="ms", tz="UTC").date())
            for rule, direction in [("V23", sides["V23"][j]), ("hour", sides["hour"][j]), ("long", 1), ("short", -1)]:
                row = dict(venue=venue, calendar=calendar, rule=rule, utc_day=day, i=i, t=t, side=direction,
                           first25_bar=steps[i], first25_side=touch_sides[i], early_side=target["direction"][i])
                row.update(entry_t=t+STEP, expiry=t+H*STEP,
                           early=False, filled=False, target_first=False, joint=False, entry=None,
                           stop=None, exit_t=None, exit_price=None, exit_reason="none",
                           net=None, stress=None, funding_bp=None)
                for delay in DELAYS:
                    row[f"lead{delay}"] = lead_reason(steps[i], touch_sides[i], direction, delay) if direction else "flat"
                row["status"] = "flat"
                if direction:
                    path = target[direction]
                    row.update(early=target["direction"][i] == direction, filled=path["valid"][i],
                               target_first=path["win"][i], status=path["why"][i], stop=path["stop"][i])
                    row["joint"] = row["early"] and row["target_first"]
                    if row["filled"]:
                        px = bars.open.iat[i + 2]
                        exit_price = path["exit"][i]
                        exit_t = t + int(path["offset"][i]) * STEP
                        fill = [(exit_t, exit_price, 1., "exit")]
                        net, cash = fees_with_funding(px, fill, direction, t + STEP, funding, FEES)
                        stressed, _ = fees_with_funding(px, fill, direction, t + STEP, funding, STRESS)
                        row.update(entry=px, exit_t=exit_t, exit_price=exit_price, exit_reason=path["reason"][i],
                                   net=net, stress=stressed, funding_bp=cash)
                for delay in DELAYS:
                    row[f"early_lead{delay}"] = row["early"] and row[f"lead{delay}"] == "same_side"
                    row[f"joint_lead{delay}"] = row["joint"] and row[f"lead{delay}"] == "same_side"
                rows.append(row)
    return rows, cardinality(venue, indices, target, (steps, touch_sides))


def summary(rows, universe):
    result = []
    keys = ["venue", "calendar", "rule"]
    for (venue, calendar, rule), group in rows.groupby(keys, sort=False):
        for side in (0, 1, -1):
            selections = group if side == 0 else group[group.side == side]
            opportunity = universe[universe.venue == venue]
            if side:
                opportunity = opportunity[opportunity.side == side]
            row = dict(venue=venue, calendar=calendar, rule=rule, side=side,
                       windows=len(selections), directions=int(selections.side.ne(0).sum()))
            for column in ("early", "filled", "target_first", "joint", "early_lead15", "early_lead89",
                           "early_lead90", "joint_lead15", "joint_lead89", "joint_lead90"):
                row[column] = int(selections[column].sum())
            for column in ("early", "early_lead15", "early_lead89"):
                row[f"{column}_universe"] = int(opportunity[column].sum())
                row[f"{column}_missed"] = row[f"{column}_universe"] - row[column]
            row.update(net_per_fill=selections.net.mean(), net_per_alert=selections.net.fillna(0).mean(),
                       stress_per_fill=selections.stress.mean())
            for reason in ("same_side", "opposite", "both_sides", "untouched", "too_early", "time_uncertain", "flat"):
                row[f"lead15_{reason}"] = int(selections.lead15.eq(reason).sum())
            result.append(row)
    return pd.DataFrame(result)


def intervals(rows):
    days = np.arange(CAL // D, END // D)
    rng = np.random.default_rng(SEED)
    starts = rng.integers(0, len(days), size=(10000, 13))
    blocks = ((starts[:, :, None] + np.arange(7)) % len(days)).reshape(10000, -1)[:, :len(days)]
    result = []
    for (venue, calendar), group in rows.groupby(["venue", "calendar"], sort=False):
        def metrics(rule):
            selected = group[group.rule == rule].assign(windows=1)
            counts = selected.groupby(selected.i // D)[["windows", "joint", "joint_lead15", "net"]].sum()
            daily = counts.reindex(days, fill_value=0).to_numpy(dtype=float)
            total = np.vstack([daily.sum(0), daily[blocks].sum(1)])
            return total[:, 1:] / total[:, :1]

        delta = metrics("V23") - metrics("hour")
        for j, metric in enumerate(("joint_rate", "joint_with_lead_rate", "net_per_alert_bp")):
            low, high = np.quantile(delta[1:, j], [.025, .975])
            result.append(dict(venue=venue, calendar=calendar, metric=metric, difference=delta[0, j],
                               low=low, high=high))
    return pd.DataFrame(result)


def run(out):
    require(not out.exists(), "choose a new output directory")
    subprocess.run(["sha256sum", "--quiet", "-c", "INPUTS.sha256"], cwd=HERE, check=True)
    published = pd.read_csv(HERE.parent / "supervised/results/calls.csv", float_precision="round_trip")
    decisions, opportunities = [], []
    for venue in SYMBOL:
        decision_rows, opportunity_rows = evaluate(venue, published)
        decisions.extend(decision_rows)
        opportunities.extend(opportunity_rows)
    rows = pd.DataFrame(decisions)
    universe = pd.DataFrame(opportunities)
    out.mkdir(parents=True, exist_ok=False)
    for name, table in (("ledger", rows), ("universe", universe), ("summary", summary(rows, universe)),
                        ("intervals", intervals(rows))):
        table.to_csv(out / f"{name}.csv", index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    run(parser.parse_args().out)
