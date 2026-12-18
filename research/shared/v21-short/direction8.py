"""Build one causal common-trend grid per frozen V21 R6 decision period."""
import numpy as np
import pandas as pd

SLOT = 8 * 3_600_000


def grid(decisions):
    """Assign episode and age on the full clock before filtering any rows."""
    x = decisions.sort_values("t").reset_index(drop=True)
    if x.period.isna().any() or x.period.nunique()!=1:
        raise ValueError("Expected one nonempty decision period")
    if not pd.api.types.is_integer_dtype(x.t) or x.t.isna().any():
        raise ValueError("Expected UTC timestamps in integer milliseconds")
    t = x.t.to_numpy(dtype=np.int64)
    if t[0]%SLOT or (np.diff(t)!=SLOT).any():
        raise ValueError("Expected a continuous UTC eight-hour grid")
    signs = ["bn_trend", "by_trend", "bn_tilt", "by_tilt"]
    if not x[signs].isin([-1,0,1]).all().all():
        raise ValueError("Invalid trend or funding sign")
    bn, by, tilt_bn, tilt_by = x[signs].to_numpy(dtype=int).T
    side = np.where(bn==by,bn,0)
    keep = side!=0
    chosen = keep & (side==tilt_bn) & (side==tilt_by)
    np.testing.assert_array_equal(chosen,x.group.eq("agree"))

    # Any intervening zero or change of sign starts a new run, independent of funding.
    rows = np.arange(len(x))
    changed = np.r_[True,side[1:]!=side[:-1]]
    first = np.maximum.accumulate(np.where(changed,rows,0))
    strength = x[["bn_adx14","by_adx14"]].to_numpy(dtype=float)[keep]
    if not np.isfinite(strength).all() or (strength<=25).any():
        raise ValueError("Each active trend needs ADX14 strictly above 25")
    adx = strength.mean(axis=1)
    return pd.DataFrame(dict(period=x.period.to_numpy()[keep],t=t[keep],side=side[keep],
                             chosen=chosen[keep],episode=t[first[keep]],age=(rows-first+1)[keep],
                             adx=adx,band=np.searchsorted([35.,45.],adx,side="right"),
                             window=np.where(t[keep]%(3*SLOT)==0,"midnight","open")))
