"""Rebuild the full joint trend clock before testing funding selection or later actions."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

from direction8 import grid
from entry8 import entries
from exit8 import exits

HERE = Path(__file__).resolve().parent
SIX = HERE.parent/"v21-consensus"
SEVEN = HERE.parent/"v21-protect"
sys.path[:0] = [str(SIX), str(SEVEN)]
from levels7 import levels
from market6 import DAY, END, HISTORY, SLOT, STEP, PERIODS, inputs, read, save, venue_data
from replay6 import decisions
from settle6 import _after_cost

RULES = ("base", "delay", "pull", "break", "invalid", "reversal", "both")
CASH = ("gross", "net", "funding", "funded", "stress_funded")


def actions(path, side, level, ref, active, chosen):
    yield "base", -1, 1, -1, 95, "expiry"
    yield "delay", -1, 2, -1, 95, "expiry"
    if not chosen:
        return
    args = level.atr, level.low4, level.high4
    plans = entries(path, side, ref, *args) if active else {"pull":(-1,-1), "break":(-1,-1)}
    for name, (j, k) in plans.items():
        if j < 0:
            yield name, -1, -1, -1, -1, "skip"
        else:
            yield name, j, k, -1, 95, "expiry"
    for name, (j, k, reason) in exits(path, side, *args).items():
        yield name, -1, 1, j, k, reason


def cash(path, side, i, k, reason, slot):
    if reason == "skip":
        assert i == k == -1
        return dict(status="skip", entry=np.nan, exit=np.nan, **dict.fromkeys(CASH, 0.))
    assert 0 < i < k <= 95
    if path[i, 4] <= 0 or path[k, 4] <= 0:
        return dict(status="missing", entry=np.nan, exit=np.nan, **dict.fromkeys(CASH, np.nan))
    x, y = path[i, 0], path[k, 3 if reason == "expiry" else 0]
    assert 0 < x < np.inf and 0 < y < np.inf
    f = 0.
    if reason == "expiry":
        assert k == 95
        rate, mark, source = slot
        assert source != "missing" and mark > 0 and np.isfinite([rate, mark]).all()
        f = -side*10000*rate*mark/x
    net = _after_cost(x, y, side, 5, 2)
    return dict(status="fill", entry=x, exit=y, gross=side*10000*(y/x-1), net=net,
                funding=f, funded=net+f, stress_funded=_after_cost(x, y, side, 10, 5)+f)


def venue_rows(clock, venue, bars, slots):
    feature = levels(bars)
    raw = bars[list("ohlcv")].to_numpy()
    for r in clock.itertuples(index=False):
        start = (r.t-int(bars.t.iat[0]))//STEP
        assert start > 0 and bars.t.iat[start] == r.t and bars.t.iat[start+95]+STEP == r.t+SLOT
        path, before = raw[start:start+96], raw[start-1]
        lev = feature.loc[r.t]
        assert lev.atr > 0
        plans = actions(path, r.side, lev, before[3], before[4] > 0, r.chosen)
        for name, entry_signal, i, exit_signal, k, reason in plans:
            row = cash(path, r.side, i, k, reason, slots[r.t+SLOT])
            yield dict(**r._asdict(), venue=venue, rule=name, entry_signal=entry_signal,
                       entry_i=i, exit_signal=exit_signal, exit_i=k, reason=reason,
                       **row, atr=lev.atr, close0=before[3], low4=lev.low4, high4=lev.high4)


def verify_previous(ledger):
    old = read(SEVEN/"results/trades.csv.gz")
    for delay, name in [(5,"base"), (10,"delay")]:
        keys = ["period","t","venue","side"]
        prev = old[(old.rule=="hold") & (old.delay==delay)].set_index(keys).sort_index()
        now = ledger[ledger.chosen & (ledger.window=="open") & (ledger.rule==name)]
        now = now.set_index(keys).sort_index()
        assert len(now)==426 and now.index.equals(prev.index)
        for field in ("entry", *CASH):
            np.testing.assert_allclose(now[field], prev[field], rtol=0, atol=1e-8)


def run(folder):
    inputs()
    for directory, manifest in [(HERE,"INPUTS.sha256"), (SEVEN,"SHA256SUMS"),
                                (SEVEN,"INPUTS.sha256"), (SIX,"SHA256SUMS")]:
        subprocess.run(["sha256sum","--quiet","-c",manifest], cwd=directory, check=True)
    archived = read(SIX/"results/decisions.csv.gz")
    rows = []
    for period in PERIODS:
        markets = venue_data(period)
        rebuilt = decisions(period, markets)
        expected = archived[archived.period==period].reset_index(drop=True)
        pd.testing.assert_frame_equal(rebuilt, expected, check_exact=True)
        clock = grid(rebuilt)
        for venue, (bars, slots) in markets.items():
            rows.extend(venue_rows(clock, venue, bars, slots))
    ledger = pd.DataFrame(rows)
    assert not ledger.duplicated(["venue","t","rule"]).any()
    assert len(ledger)==11470 and set(ledger.rule)==set(RULES)
    assert ledger.loc[ledger.status!="missing",list(CASH)].notna().all().all()
    verify_previous(ledger)
    folder.mkdir(parents=True)
    save(ledger, folder/"ledger.csv.gz")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path, required=True)
    run(parser.parse_args().output)
