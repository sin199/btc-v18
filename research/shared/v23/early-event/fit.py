"""Freeze a three-class event predictor, matching the old alert budget."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "supervised"))
from train import fit_head  # Same HGB configuration, thread limits and tree verification.
import numpy as np
import pandas as pd
from core import (TRAIN, CAL, D, H, HISTORY, STEP, START, SYMBOL, RULE, archive,
                  digest, features, probability, save, scores, select)
from predict import load
from targets import targets


def training_labels(bars):
    """Only the training prefix is available to the event constructor."""
    if len(bars) != TRAIN or bars.t.iat[-1] != START + TRAIN*STEP:
        raise ValueError("Expected exactly 215 training days")
    labels = np.asarray(targets(bars)["classes"])
    if labels.shape != (TRAIN-H,) or not np.isin(labels[HISTORY:], [-1, 0, 1]).all():
        raise ValueError("Invalid label horizon or class")
    return labels[HISTORY:].astype(int)


def calibrate(venue, values, times, original_count):
    """Count alerts only. No outcome data enters the threshold search."""
    rows = []
    # Work in integer basis points to break ties exactly on this wider grid.
    for bp in range(9000, 9976, 25):
        cuts = np.quantile(values, bp/10000, axis=0)
        sent, _ = select(values, cuts, times)
        count = int(np.count_nonzero(sent))
        rows.append(dict(venue=venue, quantile_bp=bp, quantile=bp/10000,
                         long_cut=float(cuts[0]), short_cut=float(cuts[1]),
                         long_n=int((sent == 1).sum()), short_n=int((sent == -1).sum()),
                         cal_signals=count, original_cal_signals=original_count,
                         abs_gap=abs(count-original_count)))
    best = min(rows, key=lambda r: (r["abs_gap"], abs(r["quantile_bp"]-9800),
                                    -r["quantile_bp"]))
    for row in rows:
        row["selected"] = row is best
    return best, rows


def fit(venue):
    if (TRAIN, CAL, HISTORY, H) != (215*D, 275*D, 288, 12):
        raise ValueError("Clock or training boundary changed")
    bars = archive(venue, CAL)  # Bounded np.fromfile, no held-out candles.
    old = load(venue)
    x = features(bars.iloc[:-H])
    if list(x) != old["features"] or x.shape != (CAL-H, 51):
        raise ValueError("Frozen feature schema mismatch")
    training = x.iloc[HISTORY:TRAIN-H].to_numpy()
    labels = training_labels(bars.iloc[:TRAIN])
    calibration = x.iloc[TRAIN:].to_numpy()
    times = bars.t.iloc[TRAIN:CAL-H].to_numpy()
    head = fit_head("boost", training, labels, calibration)
    if head["classes"] != [-1, 0, 1]:
        raise ValueError("Expected short/other/long in that order")
    pred = probability(head, calibration)[:, [2, 0]]
    previous, _, _ = scores(old, calibration)
    sent, _ = select(previous, old["cuts"], times)
    count = int(np.count_nonzero(sent))
    best, rows = calibrate(venue, pred, times, count)
    model = dict(venue=venue, symbol=SYMBOL[venue], features=list(x),
                 direction_head=head, score_order=["long", "short"],
                 cuts=[best["long_cut"], best["short_cut"]], quantile=best["quantile"],
                 cal_signals=best["cal_signals"], original_cal_signals=count,
                 clock={**RULE, "quantile": best["quantile"], "direction_bp": 25,
                        "breakout_lookback_bars": 6, "breakout_bp": 15,
                        "event_spacing_bars": 12, "event_latest_bars": 9,
                        "chase_bp": 10, "target_before_event_max_bars": 1},
                 train_end=int(bars.t.iat[TRAIN-1]), calibration_end=int(bars.t.iat[-1]),
                 last_fit_T=int(bars.t.iat[TRAIN-H-1]), last_selection_T=int(times[-1]),
                 train_counts={str(s): int((labels == s).sum()) for s in (-1, 0, 1)})
    print(venue, model["train_counts"], best, flush=True)
    return model, rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the frozen models")
    out = parser.parse_args().output
    out.mkdir(parents=True, exist_ok=False)
    table = []
    for venue in SYMBOL:
        model, rows = fit(venue)
        save(out/f"{venue}.json", model)
        table.extend(rows)
    pd.DataFrame(table).to_csv(out/"calibration.csv", index=False)
    save(out/"lock.json", {name: digest(out/name) for name in
                           ("bn.json", "okx.json", "calibration.csv")})
