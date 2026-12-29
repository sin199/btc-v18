"""Train a T+5 admission score without reading the held-out period."""
import argparse
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from features import build
from paths import replay

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"supervised"))
from core import CAL, H, SIDES, SYMBOL, TRAIN, archive, save, scores, select, features as original_features
from predict import load
sys.path.insert(0, str(HERE.parent))
from engine import FEES
from execution import amount


def original_calendar(bars, venue, start):
    m = load(venue)
    # Exclude the maturity tail before constructing features for decision rows.
    x = original_features(bars.iloc[:-H]).iloc[start:]
    if list(x) != m["features"]:
        raise ValueError("Original model feature schema changed")
    idx = x.index.to_numpy()
    joint, _, _ = scores(m, x.to_numpy())
    side, _ = select(joint, m["cuts"], bars.t.iloc[idx].to_numpy())
    return idx[side != 0], side[side != 0]


def signed_features(bars, indices, sides):
    assert len(indices) == len(sides) and np.isin(sides, SIDES).all()
    return pd.concat([build(bars,s).iloc[indices[sides == s]] for s in SIDES]).loc[indices]


def expected(frame, weights, intercept):
    return frame.to_numpy() @ np.asarray(weights) + float(intercept)


def fit(venue):
    # One bounded read. Only the prefix is passed to the function that uses future returns.
    bars = archive(venue, CAL)
    training = bars.iloc[:TRAIN]
    y = replay(training, delay=2)
    x_parts, targets = [], []
    for side in SIDES:
        later = y[side]
        n = len(later["valid"])
        entry = training.open.to_numpy()[3:n+3]
        net = np.where(later["valid"], amount(entry, later["exit"], side, *FEES), 0.)
        frame = build(training, side).iloc[:n]
        ready = np.isfinite(frame).all(axis=1).to_numpy()
        x_parts.append(frame.loc[ready])
        targets.append(net[ready])
    matrix = pd.concat(x_parts, ignore_index=True)
    scale = StandardScaler().fit(matrix)
    norm = scale.transform(matrix)
    model = Ridge(alpha=1000).fit(norm, np.concatenate(targets))
    weights = model.coef_/scale.scale_
    intercept = float(model.intercept_ - weights@scale.mean_)
    picks, sides = original_calendar(bars, venue, TRAIN)
    check = signed_features(bars, picks, sides)
    prediction = expected(check, weights, intercept)
    np.testing.assert_allclose(prediction, model.predict(scale.transform(check)), atol=1e-9, rtol=0)
    step = check["wait_close_bp"].to_numpy()
    cut, simple = (float(np.quantile(x, .30)) for x in (prediction,step))
    print(venue, "train", len(matrix), "calibration", len(check), "kept",
          int((prediction>=cut).sum()), int((step>=simple).sum()), flush=True)
    return dict(venue=venue, features=list(matrix), weights=weights.tolist(), intercept=intercept,
                cutoff=cut, simple_cutoff=simple, training_rows=len(matrix), calibration_alerts=len(check),
                latest_calibration_ms=int(bars.t.iat[-1]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    out = parser.parse_args().output
    if out.exists():
        parser.error("Output already exists")
    with threadpool_limits(limits=1):
        save(out, {venue: fit(venue) for venue in SYMBOL})
