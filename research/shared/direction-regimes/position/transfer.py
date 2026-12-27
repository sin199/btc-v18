"""Freeze the *same* fitted classifier on both selected and unselected clocks. No future label."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.archive import check
from near.inputs import MIN,csv
from first_move.train import candles
from premium.files import WINDOWS,EDGES,START
from .features import original,features
from .data import read
from .model import forecast
from .source import ROOT,verify


def expand(cache,market,dest):
    verify("LOCK","TRANSFER_PLAN","EXPAND_CODE")
    history = pd.read_csv(ROOT/"locked/training.csv.gz").query("used==1")
    models = json.loads((ROOT/"locked/fits.json").read_text())["fits"]
    frozen = pd.read_csv(ROOT/"locked/votes.csv.gz").set_index("t")
    observed = original()
    observed = observed[(observed.t>=EDGES[4])&observed.orig.ne(0)].sort_values("t").reset_index(drop=True)
    observed["panel"] = np.where(observed.t.mod(30*MIN)==0,"H","P")
    observed["O"] = np.sign(observed.orig)
    observed["block"] = np.asarray(EDGES)[np.searchsorted(EDGES,observed.t,side="right")-1]
    observed["selected"] = observed.t.isin(frozen.index).astype(int)
    observed["window"] = np.where(observed.t<EDGES[9],"primary","recent")
    in_range = observed.t+37*MIN <= observed.window.map({k:v[1] for k,v in WINDOWS.items()})
    discarded = observed[~in_range]
    check(discarded.selected.sum()==0 and len(observed)==73279,"registered universe")
    roster = observed[in_range].copy()
    bars = candles(market)
    data,_ = read(cache)
    groups = []
    for m in models:
        def take(g):
            return g[(g.panel==m["panel"])&(g.block==m["block"])&(g.O==m["side"])]
        h = take(history)
        g = take(roster).reset_index(drop=True).copy()
        check(m["last_close"]<m["block"]<=g.t.min() and len(h)==m["n"],"historical fit")
        thresholds = np.quantile(np.abs(h.orig),[.5,.9,.995])
        g["band"] = np.searchsorted(thresholds, np.abs(g.orig),side="left")
        i = (g.t.to_numpy()-START)//MIN
        complete = bars[i[:,None]+np.arange(-15,1),4].min(1)>0
        g["status"]="price"
        g["margin"]=0
        g["X"]=g.O
        if complete.any():
            f = features(bars,data,g.loc[complete,["t","block","orig","O"]])
            used,margin,d = forecast(f,m,"X")
            g.loc[complete,"status"] = np.where(used==1,"ok","incomplete")
            g.loc[complete,"margin"] = margin
            g.loc[complete,"X"] = d
        groups.append(g)
    output = pd.concat(groups,ignore_index=True).sort_values("t").reset_index(drop=True)
    check(output.t.is_unique and len(output)==len(roster),"one per clock")
    prior = output[output.selected==1].set_index("t").sort_index()
    check(np.array_equal(prior.index,frozen.index) and np.array_equal(prior.X,frozen.X)
          and np.array_equal(prior.margin,frozen.X_margin),"original decisions must not drift")
    dest.mkdir()
    csv(output,dest/"predictions.csv.gz")
    csv(discarded,dest/"outside_window.csv")
    counts = output.groupby(["window","panel","selected","status"]).agg(
        n=("t","size"),original_long=("O",lambda x:(x==1).sum()),new_long=("X",lambda x:(x==1).sum()))
    csv(counts.reset_index(),dest/"universe.csv")
    print("outside",len(discarded),"included",len(output),"selected",len(prior))
    print(counts.to_string())


if __name__=="__main__":
    expand(*map(Path,sys.argv[1:]))
