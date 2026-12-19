"""Separate R9's current trend, funding and prior same-window selections by clock."""
import numpy as np
import pandas as pd

HOUR = 3_600_000
SLOT = 8*HOUR
SIGNS = ["bn_trend","by_trend","bn_tilt","by_tilt","side"]


def _clock(x, shift):
    t = x.t.to_numpy()
    base = t-shift*HOUR
    if not len(t) or base[0]%SLOT or (np.diff(base)!=SLOT).any():
        raise ValueError("Expected a nonempty ordered eight-hour grid")
    window = np.where(base%(3*SLOT)==0,"midnight","open")
    np.testing.assert_array_equal(x.window,window)

    trend = np.where(x.bn_trend==x.by_trend,x.bn_trend,0)
    fund = np.where(x.bn_tilt==x.by_tilt,x.bn_tilt,0)
    chosen = (trend!=0)&(trend==fund)
    np.testing.assert_array_equal(trend,x.side)
    np.testing.assert_array_equal(chosen,x.chosen)

    # Read the old episode's count for the incoming window before observing
    # the incoming trend, even when the trend ends or reverses on this bar.
    previous, episode = 0,-1
    counts = {"midnight":0,"open":0}
    memory = np.zeros(len(t),dtype=int)
    for j,w in enumerate(window):
        if counts[w]:
            memory[j] = previous
        if trend[j]!=previous:
            episode = t[j] if trend[j] else -1
            counts = {"midnight":0,"open":0}
        if x.episode.iat[j]!=episode or x.prior.iat[j]!=counts[w]:
            raise ValueError(f"Inconsistent episode or prior at {t[j]}")
        counts[w] += int(chosen[j])
        previous = trend[j]

    sides = np.tile([-1,1],len(t))
    flags = {key:np.repeat(val,2)==sides for key,val in
             (("trend",trend),("fund",fund),("memory",memory))}
    repeat = x.chosen & (x.prior>0)
    expected = np.repeat(np.where(repeat,x.side,0),2)==sides
    np.testing.assert_array_equal(flags["trend"]&flags["fund"]&flags["memory"],expected)
    for key in ("prior","episode","phase"):
        flags[key] = np.repeat(x[key].to_numpy(),2)
    return flags


def align(grid):
    """Two rows (-1 then +1) per paired original timestamp in a single R9 period."""
    required = ["period","shift","t","window","chosen","prior","episode","phase"]+SIGNS
    if grid[required].isna().any().any() or grid.period.nunique()!=1:
        raise ValueError("Expected a single complete period")
    if not pd.api.types.is_integer_dtype(grid.t) or not grid["shift"].isin([0,4]).all():
        raise ValueError("Expected integer millisecond timestamps on clocks 0 and 4")
    if not grid[SIGNS].isin([-1,0,1]).all().all() or not pd.api.types.is_bool_dtype(grid.chosen):
        raise ValueError("Invalid sign or selection flag")
    clocks = {k:grid[grid["shift"]==k] for k in (0,4)}
    n = len(clocks[4])
    if len(clocks[0])-n not in (0,1):
        raise ValueError("Only the final original timestamp may lack a shifted partner")
    states = {k:_clock(x,k) for k,x in clocks.items()}
    paired = clocks[0].iloc[:n]
    if not np.array_equal(paired.t.to_numpy()+4*HOUR,clocks[4].t.to_numpy()):
        raise ValueError("Misaligned four-hour pairs")
    out = dict(t=np.repeat(paired.t.to_numpy(),2),side=np.tile([-1,1],n),
               window=np.repeat(paired.window.to_numpy(),2))
    for key in states[0]:
        for k in (0,4):
            out[f"{key}{k}"] = states[k][key][:2*n]
    return pd.DataFrame(out)
