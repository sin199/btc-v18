"""Align original and shifted states before valuing the fixed-direction clocks."""
from argparse import ArgumentParser
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from collect10 import ROOT, STOP, extend
from market6 import END, HISTORY, PERIODS, STEP, SLOT, read, save, venue_data
from effects10 import STATES, decompose, switches
from price10 import prices, profitable_peak
from state10 import align

NINE = ROOT.parent/"v21-repeat"
sys.path.insert(0,str(NINE))
from replay9 import check_inputs
from direction9 import build


def extend_grid(markets,grid):
    views = []
    for k in (0,4):
        a = build(markets,HISTORY,STOP,k).assign(period="main",shift=k)
        old = grid[(grid.period=="main")&(grid["shift"]==k)].reset_index(drop=True)
        pd.testing.assert_frame_equal(a.iloc[:len(old)],old,check_exact=True)
        views.append(a)
    return pd.concat(views,ignore_index=True)


def calendar(grid,period,start,end):
    original = grid.loc[grid["shift"]==0].set_index("t")
    x = align(grid)
    x = x[x.t>=start].reset_index(drop=True)
    np.testing.assert_array_equal(x.t,np.repeat(np.arange(start,end-SLOT,SLOT),2))
    assert (x.t+144*STEP<=end).all()
    x.insert(0,"period",period)
    previous = original.episode.reindex(x.t-SLOT,fill_value=-1).to_numpy()
    x["source_episode"] = np.where(x.memory0,previous,-1)
    assert (x.loc[x.memory0,"source_episode"]>=0).all()
    for v in ("bn","by"):
        x[v+"_atr"] = original[v+"_atr"].loc[x.t].to_numpy()
    return pd.concat([x,switches(x)],axis=1)


def quotes(rows,markets):
    for v,(bars,slots) in markets.items():
        tape = bars[list("ohlcv")].to_numpy()
        first = int(bars.t.iat[0])
        for r in rows.itertuples(index=False):
            i = (r.t-first)//STEP
            assert bars.t.iat[i]==r.t and bars.t.iat[i+143]+STEP==r.t+144*STEP
            path = tape[i:i+144]
            atr = getattr(r,v+"_atr")
            cash = prices(path,r.side,slots[r.t+SLOT],atr)
            yield dict(venue=v,**r._asdict(),peak=profitable_peak(path,r.side,atr),
                       **{k+"_"+c:a for k,d in cash.items() for c,a in d.items()})


def ledger(x,markets):
    active = x.trend0|x.trend4
    assert not x.loc[~active,list(STATES)].any().any()
    g = pd.DataFrame(quotes(x.loc[active],markets))
    if not len(g):
        return g
    pay = g[list(STATES)].astype(float).mul(g.late_funded,axis=0).where(g[list(STATES)],0.)
    effects = decompose(pay.loc[pay.notna().all(axis=1)]).reindex(g.index)
    np.testing.assert_allclose(effects.sum(axis=1,min_count=3),
                               (pay.s111-pay.s000).where(pay.notna().all(axis=1)),atol=1e-9)
    return pd.concat([g,effects],axis=1)


def compare9(book):
    prev = read(NINE/"results/ledger.csv.gz")
    for shift,flag,rule,clock in [(0,"trend0","base","early"),(4,"trend4","base","late"),
                                  (4,"trend4","delay","delay")]:
        keys = ["period","venue","t","side"]
        old = prev[(prev["shift"]==shift)&(prev.rule==rule)].copy()
        old["t"] -= shift*3600000
        x = book[book[flag]].set_index(keys)
        y = old.set_index(keys).loc[x.index]
        assert x.index.is_unique and len(x)==len(y)
        np.testing.assert_array_equal(x[clock+"_status"],y.status)
        for col in ["entry","exit","funded","funding","stress_funded"]:
            np.testing.assert_allclose(x[clock+"_"+col],y[col],rtol=0,atol=1e-8,equal_nan=True)


def run(folder):
    check_inputs()
    for cwd,file in [(ROOT,"INPUTS.sha256"),(NINE,"SHA256SUMS")]:
        subprocess.run(["sha256sum","--quiet","-c",file],cwd=cwd,check=True)
    grid = read(NINE/"results/grid.csv.gz")
    data = {p:venue_data(p) for p in PERIODS}
    data["extension"] = extend(data["main"],ROOT/"inputs")
    expanded = extend_grid(data["extension"],grid)
    calendars = {p:calendar(grid[grid.period==p],p,*times) for p,times in PERIODS.items()}
    calendars["extension"] = calendar(expanded,"extension",END,STOP)
    folder.mkdir(parents=True)
    save(pd.concat(calendars.values(),ignore_index=True),folder/"opportunities.csv.gz")
    # Include U of the unpaired final old slot to make the extension history auditable.
    extra_grid = expanded.loc[expanded.t>=END-SLOT//2].copy()
    extra_grid["period"] = np.where(extra_grid.t<END,"context","extension")
    save(extra_grid,folder/"new_grid.csv")
    book = pd.concat([ledger(calendars[p],data[p]) for p in PERIODS],ignore_index=True)
    compare9(book)
    save(book,folder/"ledger.csv.gz")
    extra = ledger(calendars["extension"],data["extension"]).reindex(columns=book.columns)
    save(extra,folder/"extension.csv.gz")
    print("Verified old signals and fills,",len(book),"archived and",len(extra),"new rows")


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    run(parser.parse_args().output)
