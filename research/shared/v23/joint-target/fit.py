"""Train one ordered short/other/long head, then match the old alert count."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "supervised"))
from train import fit_head  # Sets the frozen thread limits before importing NumPy.
import numpy as np
import pandas as pd
from core import (TRAIN, CAL, D, H, HISTORY, STEP, START, SYMBOL, RULE, SIDES,
                  archive, digest, features, probability, save, scores, select)
from labels import outcomes
from predict import load


def targets(training):
    """Resolve both paths on the training prefix only, including cancellations."""
    if len(training) != TRAIN or training.t.iat[-1] != START + TRAIN*STEP:
        raise ValueError("Expected only the 215 training days")
    y = outcomes(training)
    label = np.zeros(TRAIN-H, dtype=int)
    for side in SIDES:
        joint = (y["direction"] == side) & y[side]["valid"] & y[side]["win"]
        label[joint] = side
    return label[HISTORY:]


def calibrate(venue, pred, times, original_count):
    """Use only score quantiles and the number of alerts after quota/cooldown."""
    rows = []
    # Integer basis points keep both tie-breaks exact.
    for bp in range(9600, 9951, 25):
        cuts = np.quantile(pred, bp/10000, axis=0)
        sent, _ = select(pred, cuts, times)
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
        raise ValueError("Training and calibration boundaries changed")
    # archive() limits np.fromfile to the first 275 days. The final 12 bars
    # of each segment are excluded as decision times, just as in the old model.
    bars = archive(venue, CAL)
    old = load(venue)
    x = features(bars)
    if list(x) != old["features"] or x.shape != (CAL, 51):
        raise ValueError("Frozen feature schema mismatch")
    training = x.iloc[HISTORY:TRAIN-H].to_numpy()
    labels = targets(bars.iloc[:TRAIN])
    validation = x.iloc[TRAIN:CAL-H].to_numpy()
    times = bars.t.iloc[TRAIN:CAL-H].to_numpy()
    head = fit_head("boost", training, labels, validation)
    if head["classes"] != [-1, 0, 1]:
        raise ValueError("Missing training class or incorrect score order")
    pred = probability(head, validation)[:, [2, 0]]
    previous, _, _ = scores(old, validation)
    sent, _ = select(previous, old["cuts"], times)
    count = int(np.count_nonzero(sent))
    best, rows = calibrate(venue, pred, times, count)
    model = dict(venue=venue, symbol=SYMBOL[venue], features=list(x),
                 direction_head=head, score_order=["long", "short"],
                 cuts=[best["long_cut"], best["short_cut"]], quantile=best["quantile"],
                 cal_signals=best["cal_signals"], original_cal_signals=count,
                 clock={**RULE, "quantile": best["quantile"]},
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
