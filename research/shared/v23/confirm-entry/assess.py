"""Replay equal-clock confirmation rules and the opening reference."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from fit import HERE, expected, original_calendar, signed_features
from paths import replay
from labels import outcomes

sys.path.insert(0, str(HERE.parent/"joint-target"))
from evaluate import load_market
from core import EPS, H, STEP, SYMBOL
from engine import FEES, STRESS, fees_with_funding

MODES = ("V23_5m", "wait_10m", "simple_10m", "trained_10m")


def returns(bars, result, i, side, delay, funds):
    if not result["valid"][i]:
        return False, False, 0., 0., None, None, str(result["why"][i])
    t = int(bars.t.iat[i])
    opened = t+delay*STEP
    out = t+int(result["offset"][i])*STEP
    entry = float(bars.open.iat[i+delay+1])
    exit_price = float(result["exit"][i])
    leg = [(out, exit_price, 1., str(result["reason"][i]))]
    net, _ = fees_with_funding(entry, leg, side, opened, funds, FEES)
    stress, _ = fees_with_funding(entry, leg, side, opened, funds, STRESS)
    return True, bool(result["win"][i]), net, stress, entry, exit_price, str(result["reason"][i])


def evaluate(venue, frozen, source=None):
    bars, funds, start = load_market(venue, source)
    idx, sides = original_calendar(bars, venue, start)
    # The last tested T+5 remains known even when full outcome bars are cut off.
    x = signed_features(bars.iloc[:len(bars)-H+1], idx, sides)
    if list(x) != frozen["features"] or frozen["venue"] != venue:
        raise ValueError("Frozen confirmation schema mismatch")
    prediction = expected(x, frozen["weights"], frozen["intercept"])
    wait_move = x.wait_close_bp.to_numpy()
    decisions = {
        "V23_5m": np.ones(len(idx), dtype=bool),
        "wait_10m": np.ones(len(idx), dtype=bool),
        "simple_10m": wait_move >= frozen["simple_cutoff"],
        "trained_10m": prediction >= frozen["cutoff"],
    }
    old = outcomes(bars)
    late = replay(bars)
    rows = []
    for j, (i, side) in enumerate(zip(idx, sides, strict=True)):
        t = int(bars.t.iat[i])
        early = bool(old["direction"][i] == side)
        base = float(bars.close.iat[i])
        path = bars.close.iloc[i+1:i+H+1].to_numpy()
        first = np.flatnonzero(side*(path-base) >= base*.0025-EPS)
        early_confirm = bool(len(first) and (first[0]+1)*5-5.25>=10)
        bases = {1: returns(bars, old[side], i, side, 1, funds),
                 2: returns(bars, late[side], i, side, 2, funds)}
        for name, accept in decisions.items():
            delay = 1 if name=="V23_5m" else 2
            allowed = bool(accept[j])
            fill, target, net, stress, entry, exit_price, status = (
                bases[delay] if allowed else (False, False, 0., 0., None, None, "filtered")
            )
            rows.append(dict(venue=venue, period="recent" if source else "archive", model=name, t=t,
                             side=int(side), entry_time=t+delay*STEP, score=prediction[j], wait_bp=wait_move[j],
                             allowed=allowed, filled=fill, target=target, early=early,
                             joint=early and target, strict_joint=early and target and early_confirm,
                             entry=entry, exit_price=exit_price, net=net, stress=stress, status=status))
    return pd.DataFrame(rows)


def summary(ledger):
    rows = []
    for (venue, period), same in ledger.groupby(["venue","period"], sort=False):
        direct = same[same.model=="wait_10m"]
        t0 = direct.t.to_numpy()
        for name in MODES:
            g = same[same.model==name]
            np.testing.assert_array_equal(g.t, t0)
            retained = g.allowed.mean()
            random = direct.net.mean()*retained if name in ("simple_10m","trained_10m") else np.nan
            random_joint = direct.joint.sum()*retained if name in ("simple_10m","trained_10m") else np.nan
            rows.append(dict(venue=venue, period=period, model=name, reminders=len(g), allowed=int(g.allowed.sum()),
                             filled=int(g.filled.sum()), target=int(g.target.sum()), joint=int(g.joint.sum()),
                             strict_joint=int(g.strict_joint.sum()), net_bp=g.net.mean(), stress_bp=g.stress.mean(),
                             equal_count_random_net_bp=random, equal_count_random_joint=random_joint))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE/"results")
    dst = parser.parse_args().output
    frozen = json.loads((HERE/"frozen.json").read_text())
    files = HERE.parent/"joint-target"/"inputs"
    detail = pd.concat([evaluate(v,frozen[v],p) for p in (None,files) for v in SYMBOL], ignore_index=True)
    result = summary(detail)
    dst.mkdir(parents=True, exist_ok=True)
    detail.to_csv(dst/"calls.csv", index=False, float_format="%.8f")
    result.to_csv(dst/"summary.csv", index=False, float_format="%.8f")
    print(result.round(4).to_string(index=False))
