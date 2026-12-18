"""Fixed V21 direction and trade-eligibility rules at UTC four-hour closes."""
import numpy as np
import pandas as pd

BLOCK = 48
DAY = 6 * BLOCK
WINDOW = DAY + BLOCK
MIN_BP = 2 * 2 * (5 + 2)


def decide(bars, states):
    """Return aligned candidates and decisions. Every window ends at its decision bar."""
    i = states.index.to_numpy(dtype=np.int64)
    if not states.index.is_unique or ((i < 0) | (i >= len(bars)) | ((i+1) % BLOCK != 0)).any():
        raise ValueError("Expected unique four-hour closing bar indices")
    if not states.regime.isin(["warmup", "range", "trend", "expansion"]).all():
        raise ValueError("Unknown regime")
    if not states.bias.isin([-1, 0, 1]).all():
        raise ValueError("Invalid bias")
    out = pd.DataFrame({"raw_side": 0, "side": 0,
                        "gate_reason": "warmup"}, index=states.index)
    fields = ["dir_anchor", "dir_hour", "dir_room_bp", "dir_hour_bp", "dir_low", "dir_high"]
    out[fields] = np.nan
    use = (i >= WINDOW-1) & (states.regime.to_numpy() != "warmup")
    if not use.any():
        return out
    idx = i[use] + 1 - WINDOW

    def window(key):
        values = bars[key].to_numpy(dtype=float)
        return np.lib.stride_tricks.sliding_window_view(values, WINDOW)[idx]

    hi, lo, close, volume = map(window, ["h", "l", "c", "v"])
    valid = np.isfinite(close) & np.isfinite(hi) & np.isfinite(lo) & np.isfinite(volume)
    valid &= (lo > 0) & (lo <= close) & (close <= hi) & (volume >= 0)
    ok = valid.all(axis=1) & (volume[:, -1] > 0)
    ok &= (volume[:, :DAY] > 0).any(axis=1) & (volume[:, -12:] > 0).any(axis=1)
    out.loc[i[use][~ok], "gate_reason"] = "bad_data"
    if not ok.any():
        return out
    kept = i[use][ok]
    hi, lo, close, volume = (a[ok] for a in (hi, lo, close, volume))
    last = close[:, -1]

    # Center prices before summation to preserve exact ties for a flat series.
    def offset(part):
        w = volume[:, part]
        return ((close[:, part] - last[:, None]) * w).sum(1) / w.sum(1)

    anchor = offset(slice(None, DAY))
    hour = offset(slice(-12, None))
    top = hi[:, :DAY].reshape(-1, 6, BLOCK).max(2)
    bottom = lo[:, :DAY].reshape(-1, 6, BLOCK).min(2)
    ref_top, ref_low = top.max(1), bottom.min(1)
    typical = np.median((top-bottom) / close[:, BLOCK-1:DAY:BLOCK], axis=1)
    reversion = states.loc[kept, "regime"].to_numpy() == "range"
    raw = np.where(reversion, np.sign(anchor), states.loc[kept, "bias"]).astype(np.int64)
    room = 10000 * np.where(reversion, np.abs(anchor) / last, typical)
    support = -10000 * raw * hour / last
    outside = (last > ref_top) | (last < ref_low)
    reasons = np.select([raw == 0, room < MIN_BP, reversion & outside,
                         ~reversion & (support <= 0)],
                        ["no_side", "low_room", "outside_range", "against_hour"],
                        default="pass")
    out.loc[kept, "raw_side"] = raw
    out.loc[kept, "side"] = np.where(reasons == "pass", raw, 0)
    out.loc[kept, "gate_reason"] = reasons
    out.loc[kept, fields] = np.column_stack((last+anchor, last+hour, room, support,
                                               ref_low, ref_top))
    return out
