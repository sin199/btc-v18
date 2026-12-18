"""Replay only the archived V21 consensus entries. No network or order execution."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

from entry7 import entry_check
from levels7 import levels
from exits7 import fills

HERE = Path(__file__).resolve().parent
PREV = HERE.parent/"v21-consensus"
sys.path.insert(0, str(PREV))
from market6 import DAY, END, HISTORY, SLOT, STEP, inputs, read, save, venue_data
from settle6 import _after_cost

FIXED = (50, 100, 200)
RULES = ("hold", "fixed50", "fixed100", "fixed200", "struct", "atr_stop", "lock", "trail", "half")
SIZES = {"early": 18, "main": 195}


def parameters(entry, side, level):
    """Price distances frozen at the open. Only the structural rule can fall back."""
    d = 2*level.atr
    edge = level.low4 if side == 1 else level.high4
    width = side*(entry-edge) + .25*level.atr
    assert d > 0 and np.isfinite(width)
    yield "hold", "hold", 0., False
    for bp in FIXED:
        yield f"fixed{bp}", "stop", entry*bp/10000, False
    yield "struct", "stop", width if width > 0 else d, bool(width <= 0)
    yield "atr_stop", "stop", d, False
    for mode in ("lock", "trail", "half"):
        yield mode, mode, d, False


def settle(entry, side, legs, slot):
    """Compute cash flows relative to initial notional, never counting an entry twice."""
    assert sum(q for _, q, _, _ in legs) == 1
    rate, mark, source = slot
    assert source != "missing" and mark > 0 and np.isfinite([rate, mark]).all()
    gross = net = stress = adverse = funding = 0.
    for _, qty, price, why in legs:
        gross += qty*side*10000*(price/entry-1)
        net += qty*_after_cost(entry, price, side, 5, 2)
        stress += qty*_after_cost(entry, price, side, 10, 5)
        adverse_price = price*(1-side*.001) if why in ("stop", "gap") else price
        adverse += qty*_after_cost(entry, adverse_price, side, 5, 2)
        if why == "expiry":
            funding -= qty*side*10000*rate*mark/entry
    i, q, p, reason = legs[0]
    j, _, px, last = legs[-1]
    return dict(first_i=i, first_qty=q, first_price=p, first_reason=reason,
                last_i=j, last_price=px, last_reason=last, gross=gross, net=net,
                funding=funding, funded=net+funding, stress_funded=stress+funding,
                adverse_funded=adverse+funding, mark_source=source)


def replay(block, bars, slots, decisions):
    features = levels(bars)
    tape = bars[list("ohlcv")].to_numpy()
    origin = int(bars.t.iat[0])
    for r in block.itertuples():
        t, side, venue = r.t, r.side, r.venue
        state = decisions.loc[t]
        assert t % DAY in (SLOT, 2*SLOT) and r.hours == 8
        assert t+SLOT == r.exit_ms and t+STEP == r.entry_ms and r.status == "fill"
        assert side == r.consensus == state.consensus and state.group == "agree"
        lev = features.loc[t]
        check = entry_check(bars, t, side)
        assert abs(lev.adx-state[venue+"_adx14"]) < 1e-9
        assert check["entry5"] == r.entry and check["close0"] == state[venue+"_close"]
        for delay in (5, 10):
            entry = check["entry"+str(delay)]
            begin = t+delay*60000
            path = tape[(begin-origin)//STEP:(t+SLOT-origin)//STEP]
            assert len(path) == (480-delay)//5 and path[0, 0] == entry
            assert path[-1, 3] == r.exit
            for rule, mode, dist, fallback in parameters(entry, side, lev):
                legs = fills(path, side, dist, mode)
                cash = settle(entry, side, legs, slots[t+SLOT])
                if rule == "hold":
                    expected = r.funded if delay == 5 else r.delay_funded
                    assert abs(cash["funded"]-expected) < 1e-8
                    if delay == 5:
                        assert abs(cash["stress_funded"]-r.stress_funded) < 1e-8
                yield dict(period=r.period, venue=venue, t=t, side=side, delay=delay, rule=rule,
                           entry=entry, atr=lev.atr, low4=lev.low4, high4=lev.high4,
                           adx=lev.adx, rising=lev.rising, follow=check["follow"],
                           confirmation_ok=check["confirmation_ok"], move_bp=check["move_bp"],
                           dist=dist, fallback=fallback, **cash)


def verify_touches(ledger):
    prior = read(HERE.parent/"v21-risk-notes/results/touches.csv")
    main = ledger[(ledger.period == "main") & (ledger.delay == 5)]
    for v, g in main.groupby("venue"):
        y = g[g.rule == "hold"].set_index("t").funded
        for bp in FIXED:
            prev = prior[(prior.venue == v) & (prior.minutes == 475) &
                         (prior.stop_distance_bp == bp)].iloc[0]
            stopped = g[(g.rule == f"fixed{bp}") & (g.last_reason != "expiry")]
            assert len(stopped) == prev.touches
            assert (y.loc[stopped.t] > 0).sum() == prev.touched_then_net_win


def run(folder):
    subprocess.run(["sha256sum", "--quiet", "-c", "INPUTS.sha256"], cwd=HERE, check=True)
    inputs()
    subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=PREV, check=True)
    trades = read(PREV/"results/trades.csv.gz")
    eligible = trades[(trades.window == "open") & (trades.group == "agree")]
    states = read(PREV/"results/decisions.csv.gz").set_index("t", verify_integrity=True)
    rows = []
    for period, count in SIZES.items():
        dates = states[(states.period == period) & (states.group == "agree") &
                       (states.index % DAY != 0)].index
        assert len(dates) == count
        for venue, (bars, slots) in venue_data(period).items():
            block = eligible[(eligible.period == period) & (eligible.venue == venue)]
            np.testing.assert_array_equal(block.t, dates)
            rows.extend(replay(block, bars, slots, states))
    book = pd.DataFrame(rows)
    assert len(book) == sum(SIZES.values())*2*2*len(RULES)
    assert not book.duplicated(["t", "venue", "delay", "rule"]).any()
    assert np.isfinite(book.select_dtypes(include="number").to_numpy()).all()
    verify_touches(book)
    folder.mkdir(parents=True)
    save(book, folder/"trades.csv.gz")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    run(cli.parse_args().output)
