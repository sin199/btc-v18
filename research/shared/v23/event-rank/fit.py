"""Equal total weight per successful breakout. Both heads share the same sample."""
import argparse
import os
from pathlib import Path
import sys

for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[key] = "1"

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"supervised"), str(HERE.parent/"early-event")]
from core import (CAL, D, H, HISTORY, RULE, SYMBOL, TRAIN, archive, digest,
                  features, probability, save, scores, select)
from predict import load
from targets import targets


def event_weights(labels, following):
    """Equalize positive event mass after masking. Keep the total and all zeros."""
    hit = labels != 0
    if not hit.any() or (following[hit] < 0).any():
        raise ValueError("Missing event for a successful window")
    events, group, n = np.unique(following[hit], return_inverse=True, return_counts=True)
    mass = int(hit.sum())/len(events)
    weights = np.ones(len(labels))
    weights[hit] = mass/n[group]
    np.testing.assert_allclose(np.bincount(group, weights[hit]), mass, rtol=1e-12)
    np.testing.assert_allclose(weights.sum(), len(labels), rtol=1e-12)
    return weights, len(events)


def fit_head(x, y, weights, check):
    """Match supervised/train.py, adding sample weights and serializing numeric trees."""
    fit = HistGradientBoostingClassifier(
        max_depth=3, learning_rate=.06, max_iter=80, max_bins=63, min_samples_leaf=100,
        l2_regularization=2., random_state=23, early_stopping=False
    ).fit(x, y, sample_weight=weights)
    if fit.classes_.tolist() != [-1, 0, 1]:
        raise ValueError("Expected short, other and long training labels")
    trees = [[], [], []]
    for stage in fit._predictors:
        for k, tree in enumerate(stage):
            nodes = []
            for i, node in enumerate(tree.nodes):
                # Shallow leaves self-loop until the fixed three traversal steps finish.
                nodes.append([int(node["feature_idx"]), float(node["num_threshold"]),
                              i if node["is_leaf"] else int(node["left"]),
                              i if node["is_leaf"] else int(node["right"]), float(node["value"])])
            trees[k].append(nodes)
    head = dict(trees=trees, bias=fit._baseline_prediction.ravel().tolist(),
                classes=fit.classes_.tolist(), samples=len(x), positive=int((y == 1).sum()))
    p = probability(head, check)
    np.testing.assert_allclose(p, fit.predict_proba(check), atol=2e-12, rtol=0)
    return head, p[:, [2, 0]]


def calendar(pred, cuts, times, valid):
    """Missing rows cannot signal, but count as elapsed time for the cooldown."""
    grid = np.zeros((len(times), 2))
    grid[valid] = pred
    sent, _ = select(grid, cuts, times)
    return sent


def calibrate(venue, method, pred, times, valid, original_count):
    rows = []
    for bp in range(9000, 9976, 25):
        cuts = np.quantile(pred, bp/10000, axis=0)  # Only valid calibration rows.
        sent = calendar(pred, cuts, times, valid)
        count = int(np.count_nonzero(sent))
        rows.append(dict(venue=venue, method=method, quantile_bp=bp, quantile=bp/10000,
                         long_cut=float(cuts[0]), short_cut=float(cuts[1]),
                         long_n=int((sent == 1).sum()), short_n=int((sent == -1).sum()),
                         cal_signals=count, original_cal_signals=original_count,
                         abs_gap=abs(count-original_count), cal_rows=len(pred)))
    best = min(rows, key=lambda r: (r["abs_gap"], abs(r["quantile_bp"]-9800),
                                    -r["quantile_bp"]))
    for row in rows:
        row["selected"] = row is best
    return best, rows


def fit(venue, out):
    from pressure import archive_buy
    from flow_features import add

    if (TRAIN, CAL, HISTORY, H) != (215*D, 275*D, 288, 12):
        raise ValueError("Clock or training boundary changed")
    bars = archive(venue, CAL)
    old = load(venue)
    buy = archive_buy(bars, venue)
    if not buy.index.equals(bars.index):
        raise ValueError("Active volume must align with candle closes")
    frame = add(bars, buy)
    base = features(bars)
    if (list(base) != old["features"] or list(frame)[:51] != list(base) or
            frame.shape != (CAL, 59) or not frame.columns.is_unique):
        raise ValueError("Expected the original 51 columns followed by 8 flow features")
    pd.testing.assert_frame_equal(frame.iloc[:, :51], base, check_exact=True)
    valid = np.isfinite(frame.to_numpy()).all(axis=1)
    tr = np.arange(HISTORY, TRAIN-H)
    tr = tr[valid[tr]]
    ca = np.arange(TRAIN, CAL-H)
    times, mask = bars.t.to_numpy()[ca], valid[ca]
    if not len(tr) or not mask.any():
        raise ValueError("Empty common training or calibration grid")
    # No label construction on the calibration tape.
    y = targets(bars.iloc[:TRAIN])
    labels = y["classes"][tr]
    weights, n_events = event_weights(labels, y["next"][tr])
    previous, _, _ = scores(old, base.to_numpy()[ca[mask]])
    count = int(np.count_nonzero(calendar(previous, old["cuts"], times, mask)))
    table = []
    for method, x in (("weighted", base), ("weighted_flow", frame)):
        head, pred = fit_head(x.to_numpy()[tr], labels, weights, x.to_numpy()[ca[mask]])
        best, rows = calibrate(venue, method, pred, times, mask, count)
        model = dict(venue=venue, symbol=SYMBOL[venue], method=method, features=list(x),
                     direction_head=head, score_order=["long", "short"],
                     cuts=[best["long_cut"], best["short_cut"]], quantile=best["quantile"],
                     cal_signals=best["cal_signals"], original_cal_signals=count,
                     clock={**RULE, "quantile": best["quantile"], "direction_bp": 25,
                            "breakout_lookback_bars": 6, "breakout_bp": 15,
                            "event_spacing_bars": 12, "event_latest_bars": 9,
                            "chase_bp": 10, "target_before_event_max_bars": 1},
                     train_end=int(bars.t.iat[TRAIN-1]), calibration_end=int(bars.t.iat[-1]),
                     last_fit_T=int(bars.t.iat[tr[-1]]), last_selection_T=int(times[mask][-1]),
                     train_counts={str(s): int((labels == s).sum()) for s in (-1, 0, 1)},
                     train_events=n_events, train_rows=len(tr), cal_rows=len(pred),
                     train_missing=TRAIN-H-HISTORY-len(tr), cal_missing=len(ca)-len(pred))
        save(out/f"{venue}-{method}.json", model)
        print(venue, method, len(tr), n_events, model["train_counts"], best, flush=True)
        table.extend(rows)
    return table


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the frozen models")
    out = parser.parse_args().output
    out.mkdir(parents=True, exist_ok=False)
    rows = [row for venue in SYMBOL for row in fit(venue, out)]
    pd.DataFrame(rows).to_csv(out/"calibration.csv", index=False)
    save(out/"lock.json", {p.name: digest(p) for p in out.iterdir()})
