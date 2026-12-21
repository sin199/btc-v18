"""Independently check V23 diagnostic windows and simulated fills on raw 5m bars."""
import argparse
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "supervised"))
from core import CAL, D, END, H, STEP, archive
from predict import load, score_rows

sys.path.insert(0, str(HERE.parent))
from engine import SLOT, read_market

EPS = 1e-8


def first_events(values, i, reference):
    close_step = touch_step = close_side = touch_side = 0
    for step, (_, _, hi, lo, close, _) in enumerate(values[i + 1:i + 13], start=1):
        if not close_step and abs(close - reference) >= reference * .0035 - EPS:
            close_step, close_side = step, 1 if close > reference else -1
        up = hi - reference >= reference * .0025 - EPS
        down = reference - lo >= reference * .0025 - EPS
        if not touch_step and (up or down):
            touch_step = step
            touch_side = 2 if up and down else 1 if up else -1
    return close_side if close_step >= 3 else 0, touch_step, touch_side


def audit_path(values, i, side, t):
    reference = values[i, 4]
    _, entry, _, _, _, _ = values[i + 2]
    adverse = 3 if side == 1 else 2
    worst = (min if side == 1 else max)(values[i - 2:i + 1, adverse])
    distance = max(reference * .0015, min(reference * .0045, abs(reference - worst)))
    stop = reference - side * distance
    if side * (values[i + 1, adverse] - stop) <= EPS:
        return "wait_stop", stop, None
    if side * (entry - stop) <= EPS:
        return "open_stop", stop, None
    if abs(entry - reference) > reference * .0015 + EPS:
        return "deviation", stop, None
    favorable = 2 if side == 1 else 3
    goal = entry * (1 + side * .0045)
    for j, row in enumerate(values[i + 2:i + 13], start=2):
        end, open_price = int(row[0]), row[1]
        if side * (open_price - stop) <= EPS:
            return "filled", stop, (entry, end - STEP, open_price, "open_stop")
        if side * (open_price - goal) >= -EPS:
            return "filled", stop, (entry, end - STEP, open_price, "open_target")
        if side * (row[adverse] - stop) <= EPS:
            return "filled", stop, (entry, end, stop, "stop")
        if side * (row[favorable] - goal) >= -EPS:
            return "filled", stop, (entry, end, goal, "target")
    return "filled", stop, (entry, t + 12 * STEP, values[i + 12, 4], "expiry")


def verify_rows(rows, published, universe, venue):
    bars = archive(venue, END)
    values = bars.to_numpy()
    market, rates = read_market(venue)
    model = load(venue)
    predictions, _, _ = score_rows(model, bars, CAL, END - H)
    long_cut, short_cut = model["cuts"]
    events = {i: first_events(values, i, values[i, 4]) for i in range(CAL, END - H)}
    counts = {(day, s): [0, 0] for day in range(CAL // D, END // D) for s in (1, -1)}
    for i, (early, step, touch) in events.items():
        if early:
            counts[i // D, early][0] += 1
            if step >= 4 and touch == early:
                counts[i // D, early][1] += 1
    expected = list(counts.values())
    assert universe[["early", "early_lead15"]].values.tolist() == expected
    assert universe.early_lead89.tolist() == [x[1] for x in expected]
    assert not universe.early_lead90.any()

    matched = rows[rows.rule == rows.calendar]
    news = matched.reset_index(drop=True)
    orig = published.reset_index(drop=True)
    np.testing.assert_array_equal(news[["i","t","side","early","filled","joint","exit_reason"]].fillna("").values,
                                  orig[["i","t","side","early","filled","joint","exit_reason"]].fillna("none").values)
    np.testing.assert_allclose(news.net, orig.bracket, atol=EPS, equal_nan=True)
    assert len(rows) == 4 * len(orig)
    assert (rows.groupby(["calendar", "i"]).rule.nunique() == 4).all()

    bins = market.set_index("t").mark
    for r in rows.itertuples():
        i, s, t = r.i, r.side, r.t
        pv_long, pv_short = predictions[i - CAL]
        edge = {"V23": pv_long / long_cut - pv_short / short_cut,
                "hour": values[i, 4] - values[i - 12, 4], "long": 1, "short": -1}
        assert s == np.sign(edge[r.rule]) and t == values[i, 0]
        assert r.expiry == values[i + 12, 0] and r.entry_t == values[i + 1, 0]
        early, step, touch = events[i]
        assert (r.early_side, r.first25_bar, r.first25_side) == (early, step, touch)
        assert r.early == bool(s and s == early)
        assert r.early_lead15 == (r.early and step >= 4 and touch == s)
        assert r.early_lead15 == r.early_lead89 and not r.early_lead90
        assert r.joint_lead15 == (r.early_lead15 and r.target_first)
        assert r.joint_lead15 == r.joint_lead89 and not r.joint_lead90
        if not s:
            assert r.status == "flat" and not r.filled and np.isnan(r.net)
            continue
        status, stop, path = audit_path(values, i, s, t)
        assert status == r.status and abs(stop - r.stop) < EPS
        assert r.filled == bool(path)
        if path is None:
            assert np.isnan(r.net) and not r.target_first and not r.joint
            continue
        entry, exit_t, exit_price, reason = path
        assert (r.entry, r.exit_t, r.exit_reason) == (entry, exit_t, reason)
        assert abs(r.exit_price - exit_price) < EPS
        assert r.target_first == (reason in ("open_target", "target"))
        assert r.joint == (r.early and r.target_first)
        funding = 0.
        for stamp in range((r.entry_t // SLOT + 1) * SLOT, exit_t + 1, SLOT):
            rate = rates.loc[stamp]
            mark = rate.mark if np.isfinite(rate.mark) else bins.loc[stamp]
            funding -= 10000 * s * rate.rate * mark / entry
        move = exit_price / entry - 1
        assert abs(funding - r.funding_bp) < EPS
        assert abs(s * move * 10000.001 - 7 * (2 + move) + funding - r.net) < EPS
        assert abs(s * move * 10000.005 - 15 * (2 + move) + funding - r.stress) < EPS


def verify(out):
    subprocess.run(["sha256sum", "--quiet", "-c", "INPUTS.sha256"], cwd=HERE, check=True)
    def read(path):
        return pd.read_csv(path, float_precision="round_trip")

    published = read(HERE.parent / "supervised/results/calls.csv")
    ledger, universe, summary = (read(out / f"{name}.csv") for name in ("ledger", "universe", "summary"))
    counts = {}
    for venue in ("bn", "okx"):
        rows = ledger[ledger.venue == venue]
        verify_rows(rows, published[published.venue == venue], universe[universe.venue == venue], venue)
        counts[venue] = len(rows)
    for r in summary.itertuples():
        part = ledger[(ledger.venue == r.venue) & (ledger.calendar == r.calendar) & (ledger.rule == r.rule)]
        known = universe[universe.venue == r.venue]
        if r.side:
            part, known = part[part.side == r.side], known[known.side == r.side]
        assert len(part) == r.windows
        assert int(part.joint.sum()) == r.joint and int(part.joint_lead15.sum()) == r.joint_lead15
        assert r.early_missed == known.early.sum() - part.early.sum()
        assert r.early_lead15_missed == known.early_lead15.sum() - part.early_lead15.sum()
        assert np.isclose(part.net.mean(), r.net_per_fill, atol=EPS, equal_nan=True)
    print(f"Original decisions: {len(published)}. Independent paths: {counts}. Summary rows: {len(summary)}.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    verify(parser.parse_args().out)
