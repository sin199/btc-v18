"""Assemble contiguous UTC grids and settlement tables from pinned local data."""
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
LEGACY = HERE.parents[1]/"codex-b"
TREND = HERE.parent/"v21-trend/inputs"
STEP = 300_000
DAY = 288*STEP
SLOT = DAY//3
BEGIN = 1577836800000  # 2020-01-01 UTC
EARLY = 1583020800000  # 2020-03-01 UTC
HISTORY = 1640995200000
CROSS = 1740787200000  # 2025-03-01 UTC
LAST = 1765843200000   # 2025-12-16 UTC
END = 1797379200000    # 2026-12-16 UTC
FIELDS = list("ohlcv")


def inputs_ok():
    if not __debug__:
        raise RuntimeError("Enable assertions")
    subprocess.run(["sha256sum","--quiet","-c","INPUTS.sha256"],cwd=HERE,check=True)


def read(path):
    return pd.read_csv(path,float_precision="round_trip")


def tick(venue,t):
    return .01 if venue=="bn" and t<1651363200000 else .1


def load(venue):
    assert venue in ("bn","okx")
    bn = venue=="bn"
    name = "binance" if bn else "okx"
    recent = np.fromfile(HERE.parents[1]/(name+".bin"),dtype="<f8").reshape(-1,10 if bn else 9)
    np.testing.assert_array_equal(recent[:,0],np.arange(LAST,END,STEP))
    if bn:
        with np.load(HERE/"inputs/early.npz") as pre, np.load(TREND/"candles.npz") as old:
            older = np.vstack((pre["ohlcv"],old["perp"][:,:5]))
        origin = BEGIN
    else:
        history = read(HERE.parent/"w11-expansion/inputs/earlier.csv.gz").query("venue=='okx'")
        origin = LAST-365*DAY
        np.testing.assert_array_equal(history.t,np.arange(origin,LAST,STEP))
        older = history[FIELDS].to_numpy()
    bars = pd.DataFrame(np.vstack([older,recent[:,1:6]]),columns=FIELDS)
    bars.insert(0,"t",np.arange(origin,END,STEP))
    assert np.isfinite(bars.to_numpy()).all()
    assert ((bars.l>0)&(bars.l<=np.minimum(bars.o,bars.c))&
            (bars.h>=np.maximum(bars.o,bars.c))&(bars.v>=0)).all()
    for a in (bars[bars.t<1651363200000],bars[bars.t>=1651363200000]):
        if len(a):
            p = a[list("ohlc")].to_numpy()/tick(venue,a.t.iloc[0])
            np.testing.assert_allclose(p,p.round(),atol=1e-6,rtol=0)

    rates = read(LEGACY/"data"/(venue+"-funding.csv"))
    final = read(LEGACY/"versions/last-funding.csv")
    rates = pd.concat([rates,final[final.venue==venue]],ignore_index=True)
    rates["t"] = ((rates.ts_ms+SLOT//2)//SLOT)*SLOT
    assert (rates.ts_ms-rates.t).abs().max()<=1000
    rates = rates[["t","rate","mark"]]
    if bn:
        rates = pd.concat([read(HERE/"inputs/funding.csv"),read(TREND/"funding.csv"),
                           rates[rates.t>=LAST]],ignore_index=True)
        assert rates.t.iloc[0]==EARLY
    np.testing.assert_array_equal(rates.t,np.arange(rates.t.iloc[0],END+SLOT,SLOT))
    assert np.isfinite(rates.rate).all()
    slots = {}
    for r in rates.itertuples():
        j = (r.t-origin)//STEP-1
        if np.isfinite(r.mark):
            value,source = r.mark,"reported"
        elif r.t>LAST:
            value,source = recent[(r.t-LAST)//STEP-1,-1],"mark_close"
        else:
            value,source = bars.c.iat[j],"perp_close"
        assert value>0 and bars.t.iat[j]+STEP==r.t
        slots[r.t] = (r.rate,value,source)
    return bars,slots
