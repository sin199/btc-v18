"""Explain frozen margin signs without using a single test outcome."""
import json
from pathlib import Path
import sys
import pandas as pd
import numpy as np

from near.archive import check
from near.inputs import csv
from .source import ROOT, verify
from .features import ALL

PARTS = {"strength": [0], "latest": [1,2,3,4], "aligned":[5,6],
         "interest":[7,8,9], "position":[10,11,12]}


def run(dest):
    verify("LOCK", "DRIFT_PLAN", "DRIFT_CODE")
    dest.mkdir()
    tr = pd.read_csv(ROOT/"locked/training.csv.gz").query("used==1")
    obs = pd.read_csv(ROOT/"locked/features.csv.gz",float_precision="round_trip").query("version=='X'")
    pred = pd.read_csv(ROOT/"locked/votes.csv.gz")
    v = obs.merge(pred[["t","window","C","M","X","X_used","X_margin"]],on="t",validate="1:1")
    models = json.loads((ROOT/"locked/fits.json").read_text())["fits"]
    groups, ledger = [], []
    for m in models:
        side, b, panel = m["side"],m["block"],m["panel"]
        def sub(table):
            return table[(table.O==side)&(table.block==b)&(table.panel==panel)].reset_index(drop=True)
        old,g = sub(tr),sub(v)
        check(len(old)==m["n"] and not m["skip"], "nonempty fold")
        known = g.X_used.eq(1)
        h = g.loc[known].copy()
        x = (np.clip(h[ALL].to_numpy(),m["lower"],m["upper"])-m["mean"])/m["scale"]
        beta = np.subtract(*m["X"])
        part = h[["t","panel","block","O","X_margin"]].copy()
        part["intercept"] = beta[0]
        for name,cols in PARTS.items():
            part[name] = x[:,cols] @ beta[1:][cols]
        raw = part[["intercept",*PARTS]].sum(axis=1)
        check(np.array_equal(np.rint(1e8*raw),h.X_margin),"reconstruction")
        flipped = h.X.ne(side)
        part["flip"] = flipped
        for term in ("strength","position"):
            part["still_"+term] = flipped & (np.rint((raw-part[term])*1e8)<0)
        ledger.append(part)
        groups.append(dict(window=g.window.iloc[0],panel=panel,block=b,side=side,train=len(old),
                           support=m["positive"][0],oppose=m["positive"][1],n=len(g),used=len(h),
                           train_median=old.strength.median(),test_median=g.strength.median(),
                           upper=m["upper"][0],above=int((g.strength>m["upper"][0]).sum()),
                           strength_slope=beta[1],flips=int(flipped.sum()),C_flip=int(h.C.ne(side).sum()),
                           M_flip=int(h.M.ne(side).sum()),net_change=int(h.X.ne(h.M).sum()),
                           all_flip=int((flipped&h.C.ne(side)&h.M.ne(side)).sum()),
                           X_only=int((flipped&h.C.eq(side)&h.M.eq(side)).sum()),
                           still_strength=int(part.still_strength.sum()),still_position=int(part.still_position.sum()),
                           **{name:part[name].mean() for name in ["intercept",*PARTS]}))
    csv(pd.concat(ledger,ignore_index=True).sort_values("t"),dest/"decomposition.csv.gz")
    csv(pd.DataFrame(groups),dest/"blocks.csv")


if __name__=="__main__":
    run(Path(sys.argv[1]))
