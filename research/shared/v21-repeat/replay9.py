"""Price the original and shifted clocks only after freezing all covariate matches."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
SIX, SEVEN, EIGHT = [ROOT.parent/p for p in ("v21-consensus","v21-protect","v21-short")]
sys.path.insert(0,str(SIX))
from market6 import DAY, SLOT, STEP, PERIODS, inputs, read, save, venue_data
from direction9 import build
from match9 import pairs
from exit9 import evaluate

KEY = ["period","shift","window","side"]
RULES = ["base","delay","fail","protect","both"]


def check_inputs():
    inputs()
    for directory in [ROOT,EIGHT,SEVEN,SIX]:
        for filename in (["INPUTS.sha256"] if directory==ROOT else ["INPUTS.sha256","SHA256SUMS"]):
            subprocess.run(["sha256sum","--quiet","-c",filename], cwd=directory,check=True)


def freeze(markets):
    views = []
    for period, (start,end) in PERIODS.items():
        for shift in (0,4):
            g = build(markets[period],start,end,shift)
            assert np.isfinite(g.select_dtypes("number")).all().all() and (g.vol>0).all()
            views.append(g.assign(period=period,shift=shift))
    grid = pd.concat(views,ignore_index=True)
    groups = grid.loc[grid.side!=0].groupby(KEY)
    links = [pairs(g).assign(**dict(zip(KEY,k,strict=True))) for k,g in groups]
    match = pd.concat(links,ignore_index=True)
    assert not match.duplicated(["t","control_t"]).any()
    np.testing.assert_allclose(match.groupby("t").weight.sum(),1.)
    return grid,match


def execution_rows(g,data):
    for v,(bars,slots) in data.items():
        tape = bars[list("ohlcv")].to_numpy()
        for r in g.itertuples(index=False):
            j = (r.t-int(bars.t.iat[0]))//STEP
            assert bars.t.iat[j]==r.t and bars.t.iat[j+95]+STEP==r.t+SLOT
            due = (r.t//SLOT+1)*SLOT
            fills = evaluate(tape[j:j+96],r.side,getattr(r,v+"_atr"),(due-r.t)//STEP,slots[due])
            assert set(fills)==set(RULES)
            for rule, cash in fills.items():
                if cash["status"]=="fill":
                    assert np.isfinite([cash["funded"],cash["stress_funded"]]).all()
                yield dict(period=r.period,shift=r.shift,t=r.t,window=r.window,side=r.side,
                           episode=r.episode,age=r.age,prior=r.prior,chosen=r.chosen,phase=r.phase,
                           venue=v,rule=rule,**cash)


def reproduce(book):
    old = read(EIGHT/"results/ledger.csv.gz")
    labels = ["period","t","venue","rule"]
    a = old[old.rule.isin(["base","delay"])].set_index(labels).sort_index()
    b = book[(book["shift"]==0)&book.rule.isin(["base","delay"])].set_index(labels).sort_index()
    assert len(a)==8340 and a.index.equals(b.index)
    for k in ("episode","age","chosen","status","side","window","entry_i","exit_i"):
        np.testing.assert_array_equal(a[k],b[k])
    for k in ("entry","exit","gross","net","funding","funded","stress_funded"):
        np.testing.assert_allclose(a[k],b[k],atol=1e-8,rtol=0,equal_nan=True)


def run(folder):
    check_inputs()
    markets = {p:venue_data(p) for p in PERIODS}
    grid, links = freeze(markets)
    folder.mkdir(parents=True)
    save(grid,folder/"grid.csv.gz")
    save(links,folder/"pairs.csv")
    frames = [pd.DataFrame(execution_rows(g,markets[p]))
              for p,g in grid[grid.side!=0].groupby("period",sort=False)]
    book = pd.concat(frames,ignore_index=True)
    assert len(book)==(grid.side!=0).sum()*10
    reproduce(book)
    save(book,folder/"ledger.csv.gz")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--output",type=Path,required=True)
    run(cli.parse_args().output)
