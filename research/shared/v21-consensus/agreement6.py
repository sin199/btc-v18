"""Classify two venues' simultaneous decisions, keeping every UTC slot."""
import numpy as np
import pandas as pd

SLOT = 8 * 3_600_000
SIGNS = ("trend", "tilt", "side")


def _validate(frame):
    if (frame.empty or not frame.columns.is_unique or
            not {"t", *SIGNS}.issubset(frame.columns)):
        raise ValueError("Expected nonempty rows with unique time and direction columns")
    t = frame["t"]
    if not pd.api.types.is_integer_dtype(t.dtype) or t.isna().any():
        raise ValueError("Expected integer UTC milliseconds")
    clock = t.to_numpy(dtype=np.int64)
    if clock[0] % SLOT or not (np.diff(clock) == SLOT).all():
        raise ValueError("Expected ordered, uninterrupted eight-hour UTC slots")
    for field in SIGNS:
        if pd.api.types.is_bool_dtype(frame[field]) or not frame[field].isin([-1, 0, 1]).all():
            raise ValueError(f"Invalid signed value in {field}")
    trend, tilt, side = (frame[k].to_numpy(dtype=int) for k in SIGNS)
    if not np.array_equal(side, np.where(trend == tilt, trend, 0)):
        raise ValueError("Signal must follow every and only nonzero trend/tilt agreement")
    return clock


def combine(bn: pd.DataFrame, by: pd.DataFrame) -> pd.DataFrame:
    """The shared side includes single-venue calls. Only 'agree' is consensus."""
    clock = _validate(bn)
    if not np.array_equal(clock, _validate(by)):
        raise ValueError("Venue clocks differ")

    out = pd.DataFrame({"t": clock})
    for field in SIGNS:
        for prefix, frame in (("bn", bn), ("by", by)):
            out[prefix+"_"+field] = frame[field].to_numpy(dtype=int)
    for prefix, frame in (("bn", bn), ("by", by)):
        extra = frame.drop(columns=["t", *SIGNS]).reset_index(drop=True)
        out = pd.concat([out, extra.add_prefix(prefix+"_")], axis=1)

    a, b = out.bn_side, out.by_side
    single = (a != 0) ^ (b != 0)
    shared_trend = out.bn_trend == out.by_trend
    out["group"] = np.select(
        [a*b > 0, a*b < 0, (a == 0) & (b == 0), single & ~shared_trend,
         single & shared_trend & (out.bn_tilt*out.by_tilt < 0),
         single & shared_trend & (out.bn_tilt*out.by_tilt == 0)],
        ["agree", "opposite", "neither", "different", "split", "flat"], default="")
    if out.group.eq("").any():
        raise ValueError("Unclassified direction pair")
    out["side"] = np.sign(a+b).astype(int)
    return out
