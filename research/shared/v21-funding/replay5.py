"""One decision per UTC day. Form both grids before simulating any outcome."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

from bybit5 import BEGIN
from funding5 import select
from settle5 import price
from trend5 import signals

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"v21-team"))
from market import DAY, END, HISTORY, SLOT, STEP, inputs_ok, load, read

START = 1585699200000  # first BN day with 93 prior funding records
VENUES = ("binance","bybit")
PERIODS = {"early":(START,HISTORY),"binance":(HISTORY,END),"bybit":(HISTORY,END)}
MODELS = ("Signal","Trend","Carry","Reverse","Delay","Long")


def inputs():
    inputs_ok()
    subprocess.run(["sha256sum","--quiet","-c","INPUTS.sha256"],cwd=HERE,check=True)


def save(table,path):
    z = {"method":"gzip","compresslevel":6,"mtime":0} if path.suffix==".gz" else None
    table.to_csv(path,index=False,compression=z,mode="x")


def dataset(venue):
    if venue=="binance":
        return load("bn")
    assert venue=="bybit"
    with np.load(HERE/"inputs/bybit.npz") as source:
        bars = pd.DataFrame(source["ohlcv"],columns=list("ohlcv"))
    bars.insert(0,"t",np.arange(BEGIN,END,STEP))
    assert np.isfinite(bars.to_numpy()).all()
    assert ((bars.l>0)&(bars.l<=np.minimum(bars.o,bars.c))&
            (bars.h>=np.maximum(bars.o,bars.c))&(bars.v>=0)).all()
    rates = read(HERE/"inputs/funding.csv")
    np.testing.assert_array_equal(rates.t,np.arange(BEGIN,END+SLOT,SLOT))
    assert np.isfinite(rates.rate).all()
    # The first settlement coincides with the start of warm-up and is never needed.
    slots = {}
    for r in rates.iloc[1:].itertuples():
        j = (r.t-BEGIN)//STEP-1
        assert bars.t.iat[j]+STEP==r.t and bars.v.iat[j]>0
        slots[r.t] = (r.rate,bars.c.iat[j],"perp_close")
    return bars,slots


def grid_for(venue,bars,slots):
    begin = START if venue=="binance" else HISTORY
    levels = signals(bars).loc[begin:END-1]
    np.testing.assert_array_equal(levels.index,np.arange(begin,END,DAY))
    rates = pd.Series({k:v[0] for k,v in slots.items()})
    grid = select(levels,rates).reset_index()
    grid.insert(0,"venue",venue)
    grid.insert(1,"period",np.where(grid.t<HISTORY,"early",venue))
    assert not grid.why.eq("missing_rates").any()
    return grid


def fills(grid,bars,slots):
    rows = []
    for r in grid.itertuples():
        for model,s in zip(MODELS,(r.side,r.trend,r.tilt,-r.side,r.side,1),strict=True):
            if s:
                item = price(bars,slots,r.t,s,10 if model=="Delay" else 5)
            else:
                item = dict(status="skip",reason=r.why if model!="Carry" else "flat_rates")
            rows.append(dict(venue=r.venue,period=r.period,t=r.t,model=model,side=s,**item))
    book = pd.DataFrame(rows)
    assert not book.duplicated(["t","model"]).any()
    return book


def run(out):
    if out.exists():
        raise FileExistsError(out)
    inputs()
    data = {venue:dataset(venue) for venue in VENUES}
    grids = {v:grid_for(v,*data[v]) for v in VENUES}
    out.mkdir(parents=True)
    save(pd.concat(grids.values(),ignore_index=True),out/"decisions.csv.gz")
    books = [fills(grids[v],*data[v]) for v in VENUES]
    save(pd.concat(books,ignore_index=True),out/"trades.csv.gz")
    for v in VENUES:
        print(v,len(grids[v]),"days")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--output",type=Path,required=True)
    run(cli.parse_args().output)
