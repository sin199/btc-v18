"""Descriptive decomposition of the published three-way A06 predictions."""
import argparse
from pathlib import Path
from collections import defaultdict
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

HERE = Path(__file__).resolve().parent
PERIODS = {"earlier":(95,180), "main":(275,90), "extra":(365,2)}


def binary(out, key, method, y, p):
    # A literal tie carries half a correct point, never a direction recommendation.
    err = (y-p)**2
    correct = np.where(p == .5, .5, (p>.5) == y)
    out["quality"].append(dict(**key, model=method,n=len(y), actual=y.mean(),
        predicted=p.mean(), brier=err.mean(), accuracy=correct.mean(),
        auc=roc_auc_score(y,p) if len(np.unique(y))==2 else np.nan))
    return err


def interval(ix, delta, phase):
    start, length = PERIODS[phase]
    day = ix//288-start
    assert min(day)>=0 and max(day)<length
    draw = np.random.default_rng(1906061).integers(0,length,size=(10000,(length+6)//7,1))
    pick = ((draw+np.arange(7))%length).reshape(10000,-1)[:,:length]
    n = np.bincount(day,minlength=length)[pick].sum(1)
    s = np.bincount(day,weights=delta,minlength=length)[pick].sum(1)
    dist = s[n>0]/n[n>0]
    lo, hi = np.quantile(dist,[.0125,.9875])
    return dict(delta=delta.mean(), lo=lo, hi=hi, valid=len(dist))


def counts(g):
    return dict(n=len(g),continuation=(g.label=="continue").sum(),reversal=(g.label=="reverse").sum(),
                neither=(g.label=="neither").sum(), moved=(g.label!="neither").sum(),
                rate=(g.label!="neither").mean(), follow_bp=g.Follow_bp.mean(),
                predicted_side_bp=g.Flow_bp.mean())


def main(dest):
    data = pd.read_csv(HERE/"results/calls.csv",float_precision="round_trip")
    data = data[data.ready & data.fitted].copy()
    out = defaultdict(list)
    for phase, z in data.groupby("phase"):
        a = z[z.venue=="bn"]
        b = z[z.venue=="okx"]
        common = a.merge(b,on="i",validate="one_to_one",suffixes=("_bn","_okx"))
        out["overlap"].append(dict(phase=phase, bn=len(a), okx=len(b), both=len(common),
            same_impulse=(common.d_bn==common.d_okx).sum(), same_result=(common.label_bn==common.label_okx).sum()))
    for (venue,phase), g in data.groupby(["venue","phase"]):
        meta = dict(venue=venue,phase=phase)
        for target in ("movement","continuation_given_movement"):
            group = g if target=="movement" else g[g.label!="neither"]
            y = (group.label!="neither" if target=="movement" else group.label=="continue").to_numpy()
            tag = dict(**meta,target=target)
            errors = {}
            for m in ("Prior","Price","Flow","Lag","Coin"):
                if m=="Coin":
                    p = np.full(len(group),.5)
                else:
                    yes = group[m+"_continue"].to_numpy()
                    move = yes+group[m+"_reverse"].to_numpy()
                    assert (move>0).all()
                    p = move if target=="movement" else yes/move
                errors[m] = binary(out,tag,m,y,p)
            if phase!="extra":
                for a,b in (("Prior","Price"),("Price","Flow")):
                    diff = errors[a]-errors[b]
                    out["tests"].append(dict(**tag,ref=a,candidate=b,
                        **interval(group.i.to_numpy(),diff,phase)))
        risk = (g.Price_continue+g.Price_reverse)>=.5
        for level in (True,False):
            sub = g[risk==level]
            out["risk"].append(dict(**meta,flag=level,**counts(sub),
                missed=((risk!=level)&(g.label!="neither")).sum()))
        ref = np.sign(g.net15)
        review = np.sign(g.net5)
        for (orig,late),sub in g.groupby([ref.rename("orig"),review.rename("check")]):
            out["pressure"].append(dict(**meta,orig=orig,review=late,**counts(sub)))
        for choice,sub in g.groupby(g.Flow*g.d):
            out["decisions"].append(dict(**meta,orientation=choice,**counts(sub)))
        for advance in (True,False):
            sub = g[(g.net5>0)&((g.reaction_bp>0)==advance)]
            out["agreement"].append(dict(**meta,advance=advance,**counts(sub)))
    dest.mkdir(exist_ok=False,parents=True)
    for name,rows in out.items():
        pd.DataFrame(rows).to_csv(dest/(name+".csv"),index=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    main(parser.parse_args().output)
