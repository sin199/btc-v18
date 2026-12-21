"""Verify prefix invariance, fills and settled cash on the archived replay."""

import argparse
from math import isclose
from pathlib import Path
import numpy as np
import pandas as pd

from engine import START, STEP, TREND, VENUES, funding_cache, read_market, signals
from exits import simulate_exit

HERE = Path(__file__).resolve().parent


def exit_regressions():
    rows = pd.DataFrame([
        [STEP, 100., 101., 95., 99.],
        [2*STEP, 125., 126., 89., 92.],
    ], columns=["t", "open", "high", "low", "close"])
    assert simulate_exit(rows, 1, 100., 90., "fixed") == [(STEP, 120., 1., "tp2")]
    assert simulate_exit(rows, 1, 100., 90., "managed") == [(STEP, 110., .5, "tp1"), (STEP, 120., .5, "tp2")]
    rows.loc[1, "open"] = 111.
    assert simulate_exit(rows, 1, 100., 90., "managed") == [(STEP, 110., .5, "tp1"), (2*STEP, 90., .5, "stop")]
    rows.loc[1, "open"] = 105.
    assert simulate_exit(rows, 1, 100., 90., "managed") == [(2*STEP, 90., 1., "stop")]


def verify(out):
    exit_regressions()
    decisions = pd.read_csv(out/"decisions.csv.gz", usecols=["i", "t", "venue", "action"])
    trades = pd.read_csv(out/"trades.csv")
    legs = pd.read_csv(out/"fills.csv")
    for venue in VENUES:
        bars, rates = read_market(venue)
        end = len(bars)-TREND
        model = signals(bars, START, end)
        for cut in (START+23, 100_001, end-21):
            expected = model.iloc[:cut]
            pd.testing.assert_frame_equal(signals(bars.iloc[:cut], START, cut), expected, check_exact=True)
        d = decisions[decisions.venue == venue]
        np.testing.assert_array_equal(d.i, np.arange(START, end))
        np.testing.assert_array_equal(d.t, model.t.iloc[START:end])
        all_trades = trades[trades.venue == venue]
        filled = d[d.action.isin(["long", "short"])]
        groups = all_trades.groupby("i")["mode"]
        assert groups.nunique().eq(3).all() and groups.size().eq(3).all()
        np.testing.assert_array_equal(groups.size().index, filled.i)
        clocks = all_trades.query("mode == 'expiry'").sort_values("i")
        assert np.all(clocks.t.iloc[1:].to_numpy() >= clocks.expiry_t.iloc[:-1].to_numpy())
        settlements = funding_cache(bars, rates)
        for trade in all_trades.itertuples():
            expected_duration = 480 if trade.window == "trend" else 60
            assert trade.open_t == trade.t+STEP and trade.expiry_t == trade.t+expected_duration*60_000
            assert trade.entry == bars.at[trade.i+2, "open"]
            fills = legs[(legs.venue == venue) & (legs.i == trade.i) & (legs["mode"] == trade.mode)]
            assert fills.t.is_monotonic_increasing and fills.fraction.sum() == 1 and fills.t.iat[-1] == trade.exit_t
            assert fills.t.between(trade.open_t, trade.expiry_t).all()
            if trade.mode == "expiry":
                assert fills.price.iat[-1] == bars.at[trade.i+expected_duration//5, "close"]
            s = trade.side
            def net(fee, slip):
                rate, adverse = fee/10_000, slip/10_000
                paid = trade.entry*(1+s*adverse)
                gain = 0.
                for row in fills.itertuples():
                    received = row.price*(1-s*adverse)
                    funding = -s*sum(x for t, x in settlements.items() if trade.open_t < t <= row.t)
                    gain += row.fraction*(s*(received-paid)-rate*(paid+received)+funding)
                return gain/trade.entry
            assert isclose(net(5, 2)*trade.notional, trade.net, abs_tol=1e-7)
            assert isclose(net(10, 5)*trade.notional, trade.stress, abs_tol=1e-7)
    print("Verified both archives, six decision prefixes, ledger timing, exit order and cash reconciliation.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=HERE/"results")
    verify(parser.parse_args().output)
