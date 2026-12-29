"""Replay the frozen V23 joint classifier on the archive and December extension."""
import argparse
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"supervised"))
from core import CAL, D, END, EPS, H, STEP, SYMBOL, archive, digest, features, probability, scores, select, validate
from labels import outcomes
from predict import load
sys.path.insert(0, str(HERE.parent))
from engine import FEES, STRESS, fees_with_funding, funding_cache, read_market

FIRST = int(pd.Timestamp("2026-12-17", tz="UTC").timestamp()*1000)
LAST = int(pd.Timestamp("2026-12-29", tz="UTC").timestamp()*1000)
SETTLE = 8*3600*1000


def load_joint(venue):
    folder = HERE/"frozen"
    checks = json.loads((folder/"lock.json").read_text())
    if set(checks) != {"bn.json", "okx.json", "calibration.csv"}:
        raise ValueError("Unexpected freeze manifest")
    if any(digest(folder/key) != expected for key, expected in checks.items()):
        raise ValueError("Frozen artifacts differ from checksums")
    model = json.loads((folder/f"{venue}.json").read_text())
    if model["venue"] != venue or model["direction_head"]["classes"] != [-1, 0, 1]:
        raise ValueError("Wrong market or label schema")
    return model


def load_market(venue, fresh=None):
    if fresh is None:
        candles = archive(venue, END)
        checked, funding = read_market(venue)
        np.testing.assert_array_equal(checked[candles.columns], candles)
        return candles, funding_cache(checked, funding), CAL
    candles = pd.read_csv(fresh/f"{venue}.csv.gz", float_precision="round_trip")
    validate(candles)
    np.testing.assert_array_equal(candles.t, np.arange(FIRST+STEP, LAST+STEP, STEP))
    funded = pd.read_csv(fresh/f"{venue}-funding.csv", float_precision="round_trip")
    np.testing.assert_array_equal(funded.t, np.arange(FIRST, LAST+SETTLE, SETTLE))
    if not np.isfinite(funded[["rate", "mark"]]).all().all() or (funded.mark <= 0).any():
        raise ValueError("Incomplete funding evidence")
    return candles, dict(zip(funded.t, funded.rate*funded.mark, strict=True)), D


def predict_sides(bars, start, venue, joint):
    old = load(venue)
    frame = features(bars.iloc[:len(bars)-H])
    if joint["features"] != list(frame) or old["features"] != list(frame):
        raise ValueError("Feature schema differs from the weight file")
    idx = frame.index[start:].to_numpy()
    times = bars.t.iloc[idx].to_numpy()
    x = frame.iloc[start:].to_numpy()
    p_old, _, _ = scores(old, x)
    p_new = probability(joint["direction_head"], x)[:, [2, 0]]
    old_choice, _ = select(p_old, old["cuts"], times)
    new_choice, _ = select(p_new, joint["cuts"], times)
    reverse = -np.sign(bars.close.to_numpy()[idx]-bars.close.to_numpy()[idx-12]).astype(int)
    reverse = np.where(reverse == 0, new_choice, reverse)
    return idx, {"V23": old_choice, "joint": new_choice,
                 "reverse_on_joint": np.where(new_choice != 0, reverse, 0)}, p_old, p_new


def trade_result(bars, decision, i, t, side, funds):
    if not decision["valid"][i]:
        return dict(gross_bp=0., funding_bp=0., net_bp=0., stress_bp=0.,
                    exit_t=None, exit_price=None, exit_reason="none")
    exit_time = t+int(decision["offset"][i])*STEP
    exit_price = float(decision["exit"][i])
    entry = float(bars.open.iat[i+2])
    reason = str(decision["reason"][i])
    legs = [(exit_time, exit_price, 1., reason)]
    net, funding = fees_with_funding(entry, legs, side, t+STEP, funds, FEES)
    stress, _ = fees_with_funding(entry, legs, side, t+STEP, funds, STRESS)
    return dict(gross_bp=side*(exit_price/entry-1)*10_000, funding_bp=funding, net_bp=net,
                stress_bp=stress, exit_t=exit_time, exit_price=exit_price, exit_reason=reason)


def evaluate(venue, joint, fresh=None):
    bars, funds, start = load_market(venue, fresh)
    idx, choices, p_old, p_new = predict_sides(bars, start, venue, joint)
    y = outcomes(bars)
    rows = []
    for name, directions in choices.items():
        for j in np.flatnonzero(directions):
            i, side = int(idx[j]), int(directions[j])
            t = int(bars.t.iat[i])
            decision = y[side]
            early = bool(y["direction"][i] == side)
            target = bool(decision["win"][i])
            first25 = np.flatnonzero(side*(bars.close.iloc[i+1:i+H+1].to_numpy()-bars.close.iat[i])
                                     >= bars.close.iat[i]*.0025-EPS)
            strict = bool(early and target and len(first25) and (first25[0]+1)*5-.25 >= 10)
            values = p_old if name=="V23" else p_new
            rows.append(dict(period="fresh" if fresh else "archive", venue=venue, model=name, t=t,
                             day=pd.Timestamp(t-STEP, unit="ms", tz="UTC").date().isoformat(),
                             side=side, score=None if name=="reverse_on_joint" else values[j, 0 if side==1 else 1],
                             early=early, first_bar=int(y["step"][i]), filled=bool(decision["valid"][i]),
                             status=str(decision["why"][i]), target=target,
                             joint=early and target, strict_joint=strict,
                             observed_open=float(bars.open.iat[i+2]), stop=float(decision["stop"][i]),
                             **trade_result(bars, decision, i, t, side, funds)))
    return pd.DataFrame(rows)


def summarize(ledger, by_day=False):
    keys = ["period","venue","model"]+(["day"] if by_day else [])
    rows = []
    for values, g in ledger.groupby(keys, sort=False):
        groups = [("all",g)] if by_day else [("all",g),("long",g[g.side == 1]),("short",g[g.side == -1])]
        for name, a in groups:
            rows.append(dict(zip(keys, values, strict=True), side=name, alerts=len(a), early=int(a.early.sum()),
                             fills=int(a.filled.sum()), target=int(a.target.sum()), joint=int(a.joint.sum()),
                             strict_joint=int(a.strict_joint.sum()), joint_rate=a.joint.mean(),
                             gross_per_alert=a.gross_bp.mean(), net_per_alert=a.net_bp.mean(),
                             stress_per_alert=a.stress_bp.mean()))
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE/"results")
    parser.add_argument("--fresh", type=Path, default=HERE/"inputs")
    args = parser.parse_args()
    tables = [evaluate(v, load_joint(v)) for v in SYMBOL]
    for v in SYMBOL:
        tables.append(evaluate(v, load_joint(v), args.fresh))
    results = pd.concat(tables, ignore_index=True)
    for _, g in results.groupby(["period","venue"]):
        np.testing.assert_array_equal(g[g.model=="joint"].t, g[g.model=="reverse_on_joint"].t)
    args.output.mkdir(parents=True, exist_ok=True)
    totals = summarize(results)
    for name, result in (("calls",results),("summary",totals),("daily",summarize(results, True))):
        result.to_csv(args.output/f"{name}.csv", index=False, float_format="%.8f")
    print(totals.query("side == 'all'").round(4).to_string(index=False))


if __name__ == "__main__":
    main()
