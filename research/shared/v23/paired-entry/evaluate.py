"""Compare long and short on the original V23 calendar with locked training weights."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"supervised"))
from core import CAL, D, END, H, STEP, SYMBOL, archive, features, select
from labels import outcomes
from predict import load, score_rows

sys.path.insert(0, str(HERE.parent))
from engine import FEES, STRESS, fees_with_funding, funding_cache, read_market

MODES = ("V23", "reverse", "ridge")
SCOPES = ("all", "both", "one", "neither")


def decisions(bars, original, trained):
    indices = np.arange(CAL, END-H)
    joint, _, _ = score_rows(original, bars, CAL, END-H)
    original_sides, _ = select(joint, original["cuts"], bars.t.iloc[indices].to_numpy())
    used = original_sides != 0
    i, side = indices[used], original_sides[used]
    x = features(bars.iloc[:END-H]).iloc[i]
    if list(x) != trained["features"]:
        raise ValueError("Feature schema differs from frozen fit")
    margin = x.to_numpy() @ trained["weights"] + trained["intercept"]
    prior_hour = np.sign(bars.close.iloc[i].to_numpy()-bars.close.iloc[i-12].to_numpy()).astype(int)
    reverse = np.where(prior_hour != 0, -prior_hour, side)
    chosen = np.where(margin != 0, np.sign(margin), reverse).astype(int)
    return i, dict(V23=side, reverse=reverse, ridge=chosen), margin


def path_result(bars, y, side, i, rates):
    x = y[side]
    filled = bool(x["valid"][i])
    direction = y["direction"][i] == side
    target = bool(x["win"][i])
    net = stress = 0.0
    if filled:
        t = int(bars.t.iat[i])
        legs = [(t+int(x["offset"][i])*STEP, float(x["exit"][i]), 1., str(x["reason"][i]))]
        price = float(bars.open.iat[i+2])
        net, _ = fees_with_funding(price, legs, side, t+STEP, rates, FEES)
        stress, _ = fees_with_funding(price, legs, side, t+STEP, rates, STRESS)
    return dict(early=bool(direction), filled=filled, target=target,
                joint=bool(target and direction), why=str(x["why"][i]), net_bp=net, stress_bp=stress)


def evaluate(venue, trained):
    bars = archive(venue, END)
    i, signs, margins = decisions(bars, load(venue), trained)
    execution, rates = read_market(venue)
    np.testing.assert_array_equal(execution[bars.columns], bars)
    settlements = funding_cache(execution, rates)
    paths = outcomes(bars)
    rows = []
    for j, idx in enumerate(i):
        choices = {s: path_result(bars, paths, s, idx, settlements) for s in (1, -1)}
        fill_count = sum(part["filled"] for part in choices.values())
        stratum = ("neither", "one", "both")[fill_count]
        for name in MODES:
            side = int(signs[name][j])
            rows.append(dict(venue=venue, i=idx, t=int(bars.t.iat[idx]), day=(idx-CAL)//D,
                             model=name, side=side, margin_bp=margins[j], stratum=stratum,
                             **choices[side]))
    return pd.DataFrame(rows)


def summarize(ledger):
    stats = []
    for (venue, model), g in ledger.groupby(["venue", "model"], sort=False):
        for scope in SCOPES:
            a = g if scope == "all" else g[g.stratum == scope]
            stats.append(dict(venue=venue, model=model, stratum=scope, n=len(a),
                              longs=int((a.side==1).sum()), shorts=int((a.side==-1).sum()),
                              early=int(a.early.sum()), filled=int(a.filled.sum()), target=int(a.target.sum()),
                              joint=int(a.joint.sum()), mean_net_bp=a.net_bp.mean(), stress_bp=a.stress_bp.mean()))
    return pd.DataFrame(stats)


def intervals(ledger):
    rng = np.random.default_rng(231229)
    starts = rng.integers(0, 90, (10000, 13, 1))
    draws = ((starts+np.arange(7))%90).reshape(10000, -1)[:, :90]
    result = []
    for venue, f in ledger.groupby("venue", sort=False):
        for scope in ("all", "both", "one"):
            g = f if scope == "all" else f[f.stratum == scope]
            p = g.pivot(index=["day", "i"], columns="model", values="net_bp")
            if p.isna().any().any():
                raise ValueError("Paired clock mismatch")
            day = p.index.get_level_values("day")
            n = np.bincount(day, minlength=90)
            denominator = n[draws].sum(axis=1)
            for compared in ("V23", "reverse"):
                change = p.ridge-p[compared]
                totals = np.bincount(day, weights=change, minlength=90)
                ratio = totals[draws].sum(axis=1)[denominator>0]/denominator[denominator>0]
                lower, upper = np.quantile(ratio, [.025,.975])
                result.append(dict(venue=venue, stratum=scope, comparator=compared, n=len(p),
                                   delta=change.mean(), lower=lower, upper=upper))
    return pd.DataFrame(result)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=HERE/"results")
    dst = p.parse_args().output
    model = json.loads((HERE/"frozen.json").read_text())
    ledger = pd.concat([evaluate(venue, model[venue]) for venue in SYMBOL], ignore_index=True)
    stats = summarize(ledger)
    compare = intervals(ledger)
    dst.mkdir(exist_ok=True, parents=True)
    for name, table in (("calls",ledger), ("summary",stats), ("paired",compare)):
        table.to_csv(dst/f"{name}.csv", index=False, float_format="%.8f")
    print(stats.round(3).to_string(index=False))
    print(compare.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
