"""Regenerate the wave population from monthly bars, then search from alerts instead."""
from bisect import bisect_left
from collections import Counter
from pathlib import Path
import sys
import pandas as pd

from onset_clock.audit_wave import denominator, PRIMARY, RECENT
from paired_impact.independent import read, same
from .design import ROOT, inputs, check, verify, dump


def run(folder,results,dest):
    verify("CODE","LOCK","COVERAGE")
    p,_ = inputs(folder)
    extra = {int(r["t"]):int(r["R"]) for r in read(ROOT/"locked/refresh.csv.gz")}
    alerts = list(read(ROOT/"locked/calls.csv"))
    picks = {}
    for r in read(results/"opportunities.csv.gz"):
        key = (r["window"],r["clock"],int(r["lag"]),int(r["edge"]),int(r["touch"]))
        check(key not in picks,"duplicate opportunity")
        picks[key] = r
    keys = "window clock lag edge method group".split()
    reported = {tuple(row[k] for k in keys):row for row in read(results/"coverage.csv")}
    check(len(reported)==696 and len(list(read(results/"coverage.csv")))==696,"count table")
    evidence = dict(matched=len(picks),counts=len(reported),differences=0)
    prior = pd.read_csv(ROOT.parent/"premium/market/waves.csv.gz")
    for window,period in (("primary",PRIMARY),("recent",RECENT)):
        reconstructed = denominator(p,period)
        pd.testing.assert_frame_equal(prior.loc[prior.window==window,["anchor","side","touch"]]
                                      .reset_index(drop=True),reconstructed,check_exact=True)
        evidence[window] = len(reconstructed)
        for clock in ["14:50","15:50"]:
            group = [r for r in alerts if r["window"]==window and r["clock"]==clock]
            for lag in (90,180,360,390):
                for edge in (0,59):
                    clocks = (reconstructed.touch+edge*1000).tolist()
                    claims = {}
                    for r in group:
                        delivery = int(r["t"])+lag*1000
                        i = bisect_left(clocks,delivery+300000)
                        if i==len(clocks) or clocks[i]>delivery+1800000:
                            continue
                        event = reconstructed.iloc[i]
                        key = (window,clock,lag,edge,int(event.touch))
                        row = picks.pop(key)
                        check(i not in claims and int(row["anchor"])==event.anchor and
                              int(row["side"])==event.side and row["t"]==r["t"],"event mapping")
                        claims[i] = {name:int(r[name]) for name in
                                     ["W","P","trend15","fade15","fade50","long","short"]}
                        if lag==390:
                            claims[i]["R"] = extra[int(r["t"])]
                        for name,sign in claims[i].items():
                            same(name,row[name],sign)
                    fields = ["W","P","trend15","fade15","fade50","long","short"]
                    truth = reconstructed.side.tolist()
                    for name in fields+(["R"] if lag==390 else []):
                        sample = Counter((truth[j],v[name]) for j,v in claims.items())
                        for group_name,sides in [("all",(1,-1)),("up",(1,)),("down",(-1,))]:
                            total = sum(truth.count(d) for d in sides)
                            correct = sum(sample[d,d] for d in sides)
                            wrong = sum(sample[d,-d] for d in sides)
                            silent = sum(sample[d,0] for d in sides)
                            possible = correct+wrong+silent
                            unit = reported.pop((window,clock,str(lag),str(edge),name,group_name))
                            for k,v in dict(total=total,possible=possible,silent=silent,opposite=wrong,
                                            aligned=correct,missed=total-correct,outside=total-possible,
                                            recall=correct/total).items():
                                same(k,unit[k],v)
    check(not picks and not reported,"unverified rows")
    dump(evidence,dest)
    print(evidence)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
