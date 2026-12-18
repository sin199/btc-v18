"""Independent checks of causality, ledgers, event pairing and saved summaries."""
import argparse
import os
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"

import numpy as np
import pandas as pd

from evaluate import fills, targets
from features import BAR_MS, D, HERE, N, asof, load, price_factors
from score import events as original_events, ledger as original_ledger, pairing as original_pairing


def check_causal_prices(bars):
    cutoff = 275 * D + 120
    before = price_factors(bars)
    altered = bars.copy()
    altered[cutoff + 1:, 1:5] *= 1.02
    altered[cutoff + 1:, -2:] *= 0.99
    after = price_factors(altered)
    for a, b in zip(before, after):
        np.testing.assert_array_equal(a[:cutoff + 1], b[:cutoff + 1])

    source = np.array([0, 10, 20])
    query = np.array([4, 5, 12, 14, 15, 27, 34])
    found = asof(source, np.array([1, 2, 3]), query, wait_ms=5, max_age_ms=7)
    np.testing.assert_equal(found, [np.nan, 1, 1, np.nan, 2, 3, np.nan])


def check_ledger(bars, rows):
    i = rows.i.to_numpy(dtype=int)
    side = rows.side.to_numpy(dtype=int)
    gross = 10_000 * side * (rows.exit - rows.entry) / rows.entry
    slip = (rows.entry + rows.exit) * 2 / rows.entry
    fee = 5 * (rows.entry * (1 + side * 0.0002) + rows.exit * (1 - side * 0.0002)) / rows.entry
    np.testing.assert_allclose(gross, rows.gross_bp, rtol=1e-8, atol=1e-8)
    np.testing.assert_allclose(gross - slip - fee, rows.net_bp, rtol=1e-8, atol=1e-8)
    np.testing.assert_array_equal(rows.ts_ms, bars[i, 0] + BAR_MS)
    np.testing.assert_array_equal(rows.entry, bars[i + 2, 1])
    np.testing.assert_array_equal(rows.exit, bars[i + 12, 4])
    np.testing.assert_array_equal(rows.correct, (rows.exit - rows.close) * side > 0)
    np.testing.assert_array_equal(rows.delayed_correct, gross > 0)
    selected = rows[rows.nonoverlap].i
    assert (selected.diff().dropna() >= 11).all()
    _, _, _, flat_net = fills(bars, i, side, 5, 0, 0)
    np.testing.assert_allclose(flat_net, gross, rtol=1e-8, atol=1e-8)


def check_events(venue, bars, alerts, saved_events):
    _, _, new_events = targets(bars)
    old_events = original_events(bars)
    comparison = new_events[new_events.i >= (275 * D + 12)]
    np.testing.assert_array_equal(comparison[["i", "first", "side"]], old_events[["e", "first", "d"]])
    for (scope, method), group in alerts[alerts.scope != "year"].groupby(["scope", "method"], sort=False):
        expected = saved_events[(saved_events.scope == scope) & (saved_events.method == method)]
        event_subset = old_events[old_events.e.isin(expected.i)]
        old_alerts = original_ledger(bars, group.i, group.side)
        old_result = original_pairing(bars, event_subset, old_alerts)
        np.testing.assert_array_equal(old_result.hit, expected.hit, err_msg=f"{venue}, {scope}, {method}")
        np.testing.assert_array_equal(old_alerts.hit, group.hit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / "results")
    args = parser.parse_args()
    decisions = pd.read_csv(args.output / "decisions.csv.gz")
    alerts = pd.read_csv(args.output / "alerts.csv")
    events = pd.read_csv(args.output / "events.csv")
    folds = pd.read_csv(args.output / "folds.csv")
    results = pd.read_csv(args.output / "summary.csv")

    assert decisions.side.isin([-1, 0, 1]).all()
    assert not decisions.duplicated(["venue", "scope", "method", "i"]).any()
    assert (decisions.i + 12 < (decisions.fold + 30) * D).all()
    assert (folds.train_label_last < folds.cal_first).all()
    assert (folds.cal_label_last < folds.test_first).all()
    assert folds.test_label_last.max() < N
    for _, group in decisions[decisions.side != 0].groupby(["venue", "scope", "method"]):
        assert (group.i.diff().dropna() > 6).all()

    for venue in ("bn", "okx"):
        bars = load(venue)
        check_causal_prices(bars)
        a, e = alerts[alerts.venue == venue], events[events.venue == venue]
        check_events(venue, bars, a, e)
        for (scope, method), group in a.groupby(["scope", "method"]):
            check_ledger(bars, group)
            r = results[(results.venue == venue) & (results.scope == scope) & (results.method == method)]
            total = r[r.side == "all"].iloc[0]
            assert total.alerts == len(group) == r[r.side != "all"].alerts.sum()
            assert total.hits == group.hit.sum() == r[r.side != "all"].hits.sum()
            np.testing.assert_allclose(total.net_bp, group.net_bp.mean(), rtol=1e-8, atol=1e-8)
            assert len(group) == group.i.nunique()
    print(f"PASS: {len(decisions):,} decisions, {len(alerts):,} ledger rows, "
          f"{len(events):,} event rows, issuance cooldown and causal price features")


if __name__ == "__main__":
    main()
