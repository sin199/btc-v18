"""Measure the fraction of independent 20 bp moves a fixed calendar can even reach."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from paired_impact.early.waves import episodes
from paired_impact.selector.waves import match
from .design import ROOT, ARMS, verify, save, check


def run(dest):
    verify("CODE","LOCK","FORECAST_CHECK")
    base = pd.read_csv(ROOT/"locked/calls.csv")
    extra = pd.read_csv(ROOT/"locked/refresh.csv.gz",usecols=["t","R"])
    calls = base.merge(extra,how="left",on="t",validate="1:1")
    waves = episodes()
    summaries,records = [],[]
    for (w,clock),g in calls.groupby(["window","clock"]):
        ref = waves[waves.window==w]
        signed = ref.side.to_numpy()
        t = g.t.to_numpy()
        for lag in (90,180,360,390):
            for edge in (0,59):
                key = dict(window=w,clock=clock,lag=lag,edge=edge)
                fields = list(ARMS)+(["R"] if lag==390 else [])
                # Match the entire predetermined calendar, including silent slots.
                when,_ = match(ref.touch.to_numpy(),t,np.ones(len(t),int),lag,edge)
                possible = when>=0
                table = ref[["anchor","touch","side"]].copy().assign(**key,t=when)
                for name in fields:
                    side = np.zeros(len(ref),int)
                    side[possible] = g.set_index("t").loc[when[possible],name].to_numpy()
                    table[name] = side
                    for tag,mask in (("all",signed!=0),("up",signed>0),("down",signed<0)):
                        total = int(mask.sum())
                        aligned = int((mask & (side==signed)).sum())
                        opposite = int((mask & (side==-signed)).sum())
                        available = int((mask & possible).sum())
                        silent = available-aligned-opposite
                        check(silent>=0 and 0<=available<=total,"miscount")
                        summaries.append(dict(**key,method=name,group=tag,total=total,
                            possible=available,outside=total-available,silent=silent,
                            aligned=aligned,opposite=opposite,missed=total-aligned,recall=aligned/total))
                records.append(table.loc[possible])
    dest.mkdir(exist_ok=False)
    save(pd.concat(records,ignore_index=True),dest/"opportunities.csv.gz")
    result = pd.DataFrame(summaries)
    save(result,dest/"coverage.csv")
    print(result[(result.clock=="15:50")&(result.edge==0)&(result.method=="W")&
                 (result.group=="all")].to_string(index=False))


if __name__=="__main__":
    run(Path(sys.argv[1]))
