"""Causal features, portable five-class models and frozen probability policies."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.special import softmax

HERE = Path(__file__).resolve().parent
STEP = 300_000
DAY = 288 * STEP
HORIZONS = (30, 45, 60)
VENUES = ("bn", "okx")
CLASSES = ("large_down", "small_down", "flat", "small_up", "large_up")
COST = 13.
STRESS = 19.
GAP = 3_600_000
NEW_START = int(pd.Timestamp("2026-12-30T15:40:00Z").timestamp() * 1000)
NEW_END = int(pd.Timestamp("2026-12-31T02:25:00Z").timestamp() * 1000)
COLS = ["t", "open", "high", "low", "close", "volume"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    with path.open("x") as stream:
        json.dump(value, stream, allow_nan=False, sort_keys=True, separators=(",", ":"))
        stream.write("\n")


def validate(bars):
    t = bars.t.to_numpy()
    lo, hi = bars.low, bars.high
    if (len(bars) < 289 or t.dtype.kind not in "iu" or t[0] <= 0 or t[0] % STEP or
            not np.all(np.diff(t) == STEP) or not np.isfinite(bars[COLS]).all().all() or
            (lo <= 0).any() or (bars.volume <= 0).any() or
            (lo > bars[["open", "close"]].min(axis=1)).any() or
            (hi < bars[["open", "close"]].max(axis=1)).any()):
        raise ValueError("invalid, missing or unconfirmed OHLCV")


def finite_ema(series, span, size=144):
    weights = ((span - 1) / (span + 1)) ** np.arange(size)
    values = np.convolve(series.to_numpy(), weights / weights.sum(), mode="valid")
    return pd.Series(np.r_[np.repeat(np.nan, size - 1), values], index=series.index)


def features(bars):
    validate(bars)
    close, volume = bars.close, bars.volume
    log_price = np.log(close)
    r = log_price.diff() * 1e4
    vol = np.sqrt(finite_ema(r.pow(2), 24)).clip(lower=.1)
    slow_vol = np.sqrt(finite_ema(r.pow(2), 72)).clip(lower=.1)
    f = {"ewvol": vol, "vol_ratio": vol / slow_vol,
         "body": (close - bars.open) / (bars.high - bars.low).clip(lower=.01)}
    for n in (1, 3, 6, 12, 24, 48):
        change = r.rolling(n).sum()
        f[f"return_z{n}"] = (change / (vol * np.sqrt(n))).clip(-12, 12)
        f[f"efficiency{n}"] = change / r.abs().rolling(n).sum().clip(lower=1e-8)
        f[f"relative_volume{n}"] = np.log(volume.rolling(n).mean() / volume.rolling(144).mean())
    for n in (6, 12, 36, 72):
        f[f"ema_gap{n}"] = ((log_price - finite_ema(log_price, n)) * 1e4 / vol).clip(-30, 30)
    for n in (6, 14, 28):
        up = finite_ema(r.clip(lower=0), 2*n-1)
        down = finite_ema(-r.clip(upper=0), 2*n-1)
        f[f"rsi{n}"] = 100 * up / (up + down).clip(lower=1e-8)
    hour = f["return_z12"]
    quarter = f["return_z3"]
    coherent = (hour.abs() >= .7) & (f["efficiency12"].abs() >= .22) & (quarter.abs() >= .5)
    product = hour * quarter
    state = np.where(coherent & (product > 0), "continuation",
                     np.where(coherent & (product < 0), "reversal", "range"))
    f["continuation"] = np.where(state == "continuation", np.sign(hour), 0)
    f["reversal"] = np.where(state == "reversal", np.sign(quarter), 0)
    f["utc_sin"] = np.sin(2*np.pi*(bars.t % DAY)/DAY)
    f["utc_cos"] = np.cos(2*np.pi*(bars.t % DAY)/DAY)
    return pd.DataFrame(f), state


def utc_splits(times, train_end, temp_end, select_end):
    return ((times + GAP <= train_end - GAP),
            (times >= train_end) & (times + GAP <= temp_end - GAP),
            (times >= temp_end) & (times + GAP <= select_end - GAP))


def edges(sigma, multipliers):
    inner = np.maximum(COST, sigma * multipliers[0])
    outer = np.maximum(2 * inner, sigma * multipliers[1])
    return inner, outer


def labels(ret, inner, outer):
    return np.select([ret <= -outer, ret <= -inner, ret >= outer, ret >= inner],
                     [0, 1, 4, 3], default=2).astype(int)


def logits(head, x):
    family = head["family"]
    if family in ("logit", "mlp"):
        z = (x - head["mean"]) / head["scale"]
        z = z @ np.asarray(head["coef"][0]) + head["bias"][0]
        if family == "mlp":
            z = np.tanh(z) @ np.asarray(head["coef"][1]) + head["bias"][1]
        return z
    values = np.tile(head["bias"], (len(x), 1))
    for group in head["trees"]:
        for k, tree in enumerate(group):
            values[:, k] += tree_value(tree, x)
    return values


def tree_value(tree, x):
    nodes = np.asarray(tree)
    rows = np.arange(len(x))
    loc = np.zeros(len(x), dtype=int)
    while True:
        current = nodes[loc]
        leaf = current[:, 4] != 0
        if leaf.all():
            return current[:, 5]
        feature = x[rows, current[:, 0].astype(int)]
        loc = np.where(leaf, loc, np.where(feature <= current[:, 1], current[:, 2], current[:, 3])).astype(int)


def distribution(bundle, head, x, sigma):
    p = softmax(logits(head, x) / head["temperature"], axis=1)
    inner, outer = edges(sigma, bundle["multipliers"])
    points = np.asarray(bundle["support"])[None, :, :] * sigma[:, None, None]
    limits = np.column_stack([-outer, -inner, inner, outer])[:, :, None]
    points[:, 0] = np.minimum(points[:, 0], limits[:, 0])
    points[:, 1:4] = np.clip(points[:, 1:4], limits[:, :3], limits[:, 1:])
    points[:, 4] = np.maximum(points[:, 4], limits[:, 3])
    weights = np.broadcast_to(p[:, :, None] / points.shape[2], points.shape)
    cumul = np.cumsum(weights.reshape(len(x), -1), axis=1)
    range_bp = [points.reshape(len(x), -1)[np.arange(len(x)), (cumul < q).sum(axis=1)] for q in (.1, .9)]
    # Payout is computed in simple return bps before costs. Long and short use symmetric costs.
    expected = (np.expm1(points / 1e4) * 1e4 * weights).sum(axis=(1, 2))
    up = ((points > 0) * weights).sum(axis=(1, 2))
    down = ((points < 0) * weights).sum(axis=(1, 2))
    return p, expected, np.column_stack(range_bp), up, down, inner, outer


def decisions(bundle, expected, l1):
    independent = np.sign(expected).astype(int)
    return (np.where((l1 != 0) & (expected * l1 - COST >= bundle["fixed_cut"]), l1, 0),
            np.where((independent != 0) & (np.abs(expected) - COST >= bundle["free_cut"]), independent, 0),
            independent)


def load(venue, folder=HERE/"frozen"):
    path = folder / (venue + ".json")
    lock = json.loads((folder/"lock.json").read_text())
    if venue not in VENUES or digest(path) != lock[venue]:
        raise ValueError("V23-Q frozen weights changed")
    output = json.loads(path.read_text())
    if output["version"] != "V23-Q1" or output["venue"] != venue or tuple(output["classes"]) != CLASSES:
        raise ValueError("unexpected V23-Q model")
    return output
