"""Rank the sum of two frozen scores. This step never opens a test label or a quote."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.special import expit

from onset_clock.predict import design
from .base import HERE,check,verify,save
from .forecast import select

SCALE = 100_000_000
GATES = {"Z":"X","ZB":"B","ZD":"D"}
OLD = ["Z","ZB","ZD","F","O","U"]
CONTROLS = ["X_on_Z","fade60","long","short"]
ARMS = OLD+CONTROLS


def points(features,call,model,tag):
    """Check the signed score against the earlier lock before using its magnitude-free sum."""
    names=model["fields"][:]
    if tag=="D":
        names[-3:]=["delay_dev60","delay_d5","delay_d15"]
    if tag=="B":
        names=names[:-3]
    x=features[names].to_numpy()
    valid=np.isfinite(x).all(axis=1)
    check(np.array_equal(valid,call[tag+"_ok"]),"unchanged availability")
    result=np.zeros(len(x),dtype=np.int64)
    seen=np.zeros(len(x),dtype=bool)
    for item in model["parameters"]:
        mask=(call.block.to_numpy()==item["start"])&valid
        fit=item["B" if tag=="B" else "X"]
        a=design(x[mask],np.asarray(fit["mean"]),np.asarray(fit["sd"]))
        u,d=expit(a@fit["up"]),expit(a@fit["down"])
        check(np.array_equal(np.rint((u-d)*SCALE),call.loc[mask,tag+"_score"]),"frozen signed score")
        result[mask]=np.rint((u+d)*SCALE).astype(np.int64)
        seen[mask]=True
    check(np.array_equal(valid,seen),"unknown block")
    return result,valid


def rank(values,valid,old):
    check((values>=0).all() and (np.abs(old)==1).all(),"bad rank input")
    return select((values*old).tolist(),valid.tolist()).assign(score=values)


def run(dest):
    verify("LOCK","TIMING_DESIGN")
    root=HERE/"locked"
    call=pd.read_csv(root/"calls.csv")
    features=pd.read_csv(root/"features.csv.gz",float_precision="round_trip")
    fit=json.loads((root/"models.json").read_text())
    check(call.t.equals(features.t) and call.t.is_monotonic_increasing and call.t.is_unique,"calendar")
    out=call[["t","window","block","old"]].copy()
    old=call.old.to_numpy()
    for name,tag in [*GATES.items(),("F",None)]:
        if tag:
            values,valid=points(features,call,fit,tag)
        else:
            span=features.span60.to_numpy()
            valid=np.isfinite(span)
            values=np.rint(np.where(valid,span,0.)*SCALE).astype(np.int64)
        ranked=rank(values,valid,old)
        out=pd.concat([out,ranked.drop(columns="raw").add_prefix(name+"_")],axis=1)
    out["O_sent"]=np.where(call.X_sent!=0,old,0)
    out["U_sent"]=old
    for name,d in zip(CONTROLS,(call.X_raw,call.fade60,1,-1),strict=True):
        out[name+"_sent"]=np.where(out.Z_sent!=0,d,0)
    save(out,dest)
    print("nonzero by gate",out.filter(like="_sent").ne(0).groupby(out.window).sum().to_dict())


if __name__=="__main__":
    run(Path(sys.argv[1]))
