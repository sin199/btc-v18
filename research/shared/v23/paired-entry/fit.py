"""Freeze the expected long-minus-short bracket net bp on the first 215 days."""
import argparse
import json
import os
from pathlib import Path
import sys

for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[name] = "1"

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"supervised"), str(HERE.parent)]
from core import D, H, HISTORY, START, STEP, TRAIN, archive, features
from labels import outcomes
from engine import FEES, amount


def fit(venue):
    """Return raw-feature coefficients after checking the serialized predictor."""
    if (TRAIN, HISTORY, H, FEES) != (215*D, 288, 12, (5, 2)):
        raise ValueError("Training clock or costs changed")
    # archive passes a bounded count to np.fromfile. No calibration/test candle,
    # funding record or held-out call is read, even for feature construction.
    bars = archive(venue, TRAIN)
    if len(bars) != TRAIN or bars.t.iat[-1] != START+TRAIN*STEP:
        raise ValueError("Unexpected training boundary")
    i = np.arange(HISTORY, TRAIN-H)
    frame = features(bars).iloc[i]
    labels = outcomes(bars)
    entry = bars.open.to_numpy()[i+2]
    net = {}
    for side in (1, -1):
        result = labels[side]
        fill = result["valid"][i]
        net[side] = np.zeros(len(i))
        net[side][fill] = amount(entry[fill], result["exit"][i[fill]], side, *FEES)
    # Keep every opportunity. A canceled side pays no cost and contributes zero.
    target = net[1]-net[-1]
    x = np.ascontiguousarray(frame, dtype=float)
    if x.shape != (61620, 51) or not np.isfinite(target).all():
        raise ValueError("Unexpected training rows, feature count or label")
    scale = StandardScaler().fit(x)
    z = scale.transform(x)
    ridge = Ridge(alpha=1000., solver="cholesky").fit(z, target)
    weights = ridge.coef_/scale.scale_
    intercept = float(ridge.intercept_ - scale.mean_ @ weights)
    model = dict(features=frame.columns.tolist(), weights=weights.tolist(),
                 intercept=intercept, rows=len(i))
    frozen = json.loads(json.dumps(model, allow_nan=False))
    exported = frame[frozen["features"]].to_numpy() @ frozen["weights"] + frozen["intercept"]
    expected = ridge.predict(z)
    np.testing.assert_allclose(exported, expected, atol=1e-10, rtol=0)
    np.testing.assert_array_equal(np.sign(exported), np.sign(expected))
    print(venue, len(i), "rows, last T", int(bars.t.iat[i[-1]]),
          "last expiry", int(bars.t.iat[i[-1]+H]), "max error", np.abs(exported-expected).max())
    return frozen


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE/"frozen.json")
    output = parser.parse_args().output
    models = {venue: fit(venue) for venue in ("bn", "okx")}
    text = json.dumps(models, allow_nan=False, sort_keys=True, separators=(",", ":"))
    with output.open("x", encoding="utf-8") as f:
        f.write(text+"\n")
    print(output)
