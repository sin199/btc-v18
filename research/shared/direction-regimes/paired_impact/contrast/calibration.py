"""Diagnostic only. Build labels for the entire candidate population after roster lock."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from ..base import check, save, inputs, M, START
from ..early.learn import first_goal
from ..independent import verify_files
from .ranking import ROOT, D


def extract(source, dest):
    verify_files(ROOT,"LOCK")
    p,_ = inputs(source)
    c = pd.read_csv(ROOT/"locked/ranks.csv.gz")
    ix = (c.t.to_numpy()-START)//M
    valid = np.lib.stride_tricks.sliding_window_view(p[:,4],37)[ix].min(axis=1) > 0
    ids = ix[valid]
    sides = [first_goal(p, ids, k) for k in (3,6)]
    table = c[["t"]].assign(valid=valid, fast=0, slow=0)
    table.loc[valid,["fast","slow"]] = np.column_stack(sides)
    save(table, dest)


def auc(y, value):
    flag = np.asarray(y,bool)
    n = int(flag.sum())
    if n == 0 or n == len(y):
        return None
    return (rankdata(value)[flag].sum()-n*(n+1)/2)/(n*(len(y)-n))


def run(labels, dest):
    verify_files(ROOT,"LOCK")
    verify_files(D,"LOCK")
    x = pd.read_csv(ROOT/"locked/ranks.csv.gz",float_precision="round_trip")
    y = pd.read_csv(labels)
    check(len(x)==len(y) and x.t.equals(y.t), "candidate labels")
    data = x.merge(y,on="t",validate="1:1")
    tr = pd.read_csv(D/"model/training.csv")
    for key in ["up","down"]:
        data[key+"_prior"] = data.block.map((tr.set_index("block")[key]/tr.set_index("block").n))
    check(data.up_prior.notna().all() and data.down_prior.notna().all(),"fold")
    data["truth"] = np.where(data.fast == data.slow,data.fast,0)
    data["opportunity"] = (data.truth!=0)
    data["mass"] = data.up+data.down
    data["ratio"] = data.up/data.mass
    data["mass_prior"] = data.up_prior + data.down_prior
    data["ratio_prior"] = data.up_prior/data.mass_prior
    rows = []
    for field in ["block","window"]:
        for label,g in data.groupby(field):
            part = g[g.valid]
            for name,key in [("up","up"),("down","down"),("opportunity","mass"),
                             ("up_if_opportunity","ratio")]:
                v = part.loc[part.opportunity] if key=="ratio" else part
                truth = (v.truth != 0) if key=="mass" else (v.truth == (-1 if key=="down" else 1))
                model = v[key].to_numpy()
                prior = v[key+"_prior"].to_numpy()
                actual = truth.to_numpy().astype(float)
                error = np.square(model-actual).mean()
                reference = np.square(prior-actual).mean()
                rows.append(dict(group=field, segment=str(label), target=name, candidates=len(g),
                             missing=int((~g.valid).sum()), n=len(v), positives=int(truth.sum()),
                             observed=actual.mean(), forecast=model.mean(), baseline=prior.mean(),
                             brier=error, prior_brier=reference, improvement=reference-error,
                             auc=auc(truth, model), prior_auc=auc(truth, prior)))
    save(pd.DataFrame(rows), dest)


def reconcile(labels, market, dest):
    term = pd.read_csv(labels).set_index("t")
    roster = pd.read_csv(ROOT/"locked/roster.csv")
    quotes = pd.read_csv(market/"quotes.csv.gz")
    rows = []
    for delay, col in [(180,"fast"),(360,"slow")]:
        q = quotes.loc[quotes.lag == delay].set_index("t")
        for window,g in roster.groupby("window"):
            for m in ["N","S","F"]:
                t = g.loc[g["take_"+m],"t"]
                a,b = term.loc[t], q.loc[t]
                hit = (b.pre_sec < 0) & b.hit_sec.between(300,1799)
                side = b.first_side.where(hit,0)
                rows.append(dict(window=window, method=m, lag=delay, n=len(t), unavailable=int((~a.valid).sum()),
                                 comparable=int(a.valid.sum()), changed=int((a.valid & (a[col]!=side)).sum()),
                                 no_price=int((b.entry==0).sum())))
    save(pd.DataFrame(rows), dest)


if __name__=="__main__":
    {"extract":extract, "score":run, "compare":reconcile}[sys.argv[1]](*map(Path,sys.argv[2:]))
