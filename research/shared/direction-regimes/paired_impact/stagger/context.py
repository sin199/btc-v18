"""Post-lock descriptive check only. Nothing here changes times, labels, thresholds or eligibility."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from onset_clock.audit_lock import rebuild
from ..base import M,START,OLD,inputs,previous,check,save
from ..audit_model import verify
from .lock import HERE


def before(folder,out):
    verify("STAGGER")
    previous("locked/models.json")
    models = json.loads((OLD/"locked/models.json").read_text())
    p,s = inputs(folder)
    log = pd.read_csv(HERE/"locked/selected.csv")
    rows,fields = [],[]
    for fit in models["fits"]:
        g = log[log.block==fit["block"]].copy()
        if not len(g):
            continue
        ix = ((g.t-START)//M).to_numpy()
        z = (rebuild(p,s,ix)-fit["full"]["mean"])/fit["full"]["sd"]
        cols = np.abs(z)>4
        check(np.array_equal(g.outside,cols.sum(1)),"clip flags")
        fields.append(pd.concat([g[["window","clock","t"]],pd.DataFrame(cols,columns=models["features"],
                      index=g.index)],axis=1))
        for row,i in zip(g.itertuples(),ix,strict=True):
            # K starts just before T. L starts at the last quiet close. R starts before its surge.
            previous_bar = i-1 if row.clock=="K" else i-row.distance-int(row.clock=="R")
            px = int(p[previous_bar,3])
            segment = p[previous_bar+1:i+1]
            check((segment[:,4]>0).all() and px>0,"earlier reference")
            u = int(segment[:,1].max())*500>=501*px
            d = int(segment[:,2].min())*500<=499*px
            finished = int(p[i,3])
            move = int(np.sign(finished-px)) if abs(finished-px)*500>=px else 0
            rows.append(dict(t=row.t,window=row.window,clock=row.clock,d=row.direction,
                        age_min=i-previous_bar,clipped=row.outside>0,prior=px,close=finished,
                        pre_up=u,pre_down=d,at_decision=u or d,
                        above_at_close=move==1,below_at_close=move==-1,
                        same_at_close=move*row.direction==1,opposite_at_close=move*row.direction==-1))
    frame = pd.DataFrame(rows)
    clip = pd.concat(fields).groupby(["window","clock"])[models["features"]].sum().reset_index()
    totals = frame.assign(n=1).groupby(["window","clock"])[["n","clipped","pre_up","pre_down","at_decision",
                 "above_at_close","below_at_close","same_at_close","opposite_at_close"]].sum().reset_index()
    out.mkdir(exist_ok=False,parents=True)
    save(frame,out/"earlier.csv.gz")
    save(clip,out/"clipped.csv")
    save(totals,out/"before.csv")
    print(totals.to_string(index=False))


def after(context,score,out):
    log = pd.read_csv(context/"earlier.csv.gz")
    g = pd.read_csv(score/"ledger.csv.gz")
    z = g[(g.method=="O")&g.lag.isin([180,360])].merge(log,on=["clock","window","t","d"],
                                                      validate="m:1")
    check(len(z)==2*len(log),"all signals")
    z = z.assign(n=1,before_only=z.at_decision&~z.pre_move,any_prior=z.at_decision|z.pre_move,
                 early_clear=z.early&~z.at_decision,early_with_prior=z.early&z.at_decision,
                 first_recent_clear=~z.at_decision&~z.pre_move,
                 right_clear=z.right&~z.at_decision&~z.pre_move)
    result = z.groupby(["window","clock","lag"])[["n","right","early","at_decision","pre_move",
                    "before_only","any_prior","first_recent_clear","right_clear","early_clear",
                    "early_with_prior"]].sum().reset_index()
    save(result,out)
    print(result.to_string(index=False))


if __name__=="__main__":
    {"before":before,"after":after}[sys.argv[1]](*map(Path,sys.argv[2:]))
