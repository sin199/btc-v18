"""Use separate Bybit warm-ups to preserve every R5 historical decision."""
import subprocess

import numpy as np
import pandas as pd

from collect6 import HERE, PREVIOUS, ORIGIN, EARLY, BEGIN, STEP, SLOT, DAY
import replay5 as old
from replay5 import HISTORY, END, read, save

PERIODS = {"early":(EARLY,HISTORY),"main":(HISTORY,END)}
VENUES = ("bn","by")


def inputs():
    old.inputs()
    subprocess.run(["sha256sum","--quiet","-c","INPUTS.sha256"],cwd=HERE,check=True)


def earlier_bybit(resolution="five"):
    with np.load(HERE/"inputs/bybit.npz") as new, np.load(PREVIOUS/"inputs/bybit.npz") as prev:
        tail = (HISTORY-BEGIN)//STEP
        tape = np.vstack((new["ohlcv"],prev["ohlcv"][:tail]))
    bars = pd.DataFrame(tape,columns=list("ohlcv"))
    bars.insert(0,"t",np.arange(ORIGIN,HISTORY,STEP))
    audit = read(HERE/"inputs/closes.csv")
    idx = (audit.end-ORIGIN)//STEP-1
    np.testing.assert_array_equal(bars.c.iloc[idx],audit.five)
    assert resolution in ("five","minute","four")
    if resolution!="five":
        # Sensitivity only. Replace disputed boundary closes. Keep valid candle ranges.
        bars.loc[idx,"c"] = audit[resolution].to_numpy()
        bars["h"] = np.maximum(bars.h,bars.c)
        bars["l"] = np.minimum(bars.l,bars.c)
    assert np.isfinite(bars.to_numpy()).all()
    assert ((bars.l>0)&(bars.l<=np.minimum(bars.o,bars.c))&
            (bars.h>=np.maximum(bars.o,bars.c))&(bars.v>=0)).all()
    newer = read(PREVIOUS/"inputs/funding.csv")
    rates = pd.concat([read(HERE/"inputs/funding.csv"),newer[newer.t<=HISTORY]])
    np.testing.assert_array_equal(rates.t,np.arange(ORIGIN,HISTORY+SLOT,SLOT))
    slots = {}
    for r in rates.iloc[1:].itertuples():
        j = (r.t-ORIGIN)//STEP-1
        assert bars.v.iat[j]>0 and bars.t.iat[j]+STEP==r.t and np.isfinite(r.rate)
        slots[r.t] = (r.rate,bars.c.iat[j],"perp_close")
    return bars,slots


def venue_data(period):
    start,end = PERIODS[period]
    bn,slots = old.dataset("binance")
    if period=="early":
        bn = bn[bn.t<end].reset_index(drop=True)
        slots = {t:value for t,value in slots.items() if t<=end}
    data = {"bn":(bn,slots),"by":earlier_bybit() if period=="early" else old.dataset("bybit")}
    for bars,settled in data.values():
        np.testing.assert_array_equal(bars.t,np.arange(bars.t.iat[0],end,STEP))
        assert all(t in settled for t in range(start-93*SLOT,end+SLOT,SLOT))
    return data
