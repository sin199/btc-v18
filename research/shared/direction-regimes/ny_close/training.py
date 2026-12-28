"""Small, versioned targets for a network-free reproduction of the 12 fits.

Only the prefix used by at least one half-year training fold is ever exported.
Financial data and scores from later test blocks are not model inputs.
"""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd
from onset_clock.predict import estimate,points
from .audit_forecast import first,fit
from .design import ROOT, HEAD, FULL, START, M, DAY, DATES, inputs, check, verify, fingerprint, dump, save


def extract(source,dest):
    verify("FORECAST_CHECK","LOCK","FIT_CODE")
    p,_ = inputs(source)
    max_end = DATES[-2]-DAY
    prefix = p[:(max_end-START)//M]
    rows = []
    visible = pd.read_csv(ROOT/"locked/visible.csv.gz")
    for r in visible.itertuples():
        if r.t+37*M>max_end or not np.isfinite(r.r50):
            continue
        if min(prefix[r.i:r.i+37,4])<=0:
            continue
        rows.append((r.t,first(prefix,r.i,3),first(prefix,r.i,6)))
    y = pd.DataFrame(rows,columns=["t","fast","slow"])
    check(y.t.is_unique and y.t.is_monotonic_increasing and y.t.max()+37*M<=max_end,
          "used history only")
    save(y,dest)
    print(len(y),"distinct training records, last label available at",int(y.t.max()+37*M))


def verify_replay(labels,report):
    verify("CODE","LOCK","FORECAST_CHECK","FIT_CODE","TRAINING")
    y = pd.read_csv(labels)
    visible = pd.read_csv(ROOT/"locked/visible.csv.gz")
    raw = pd.read_csv(ROOT/"locked/calls.csv")
    refresh = pd.read_csv(ROOT/"locked/refresh.csv.gz")
    check(raw.t.equals(refresh.t) and raw.block.equals(refresh.block),"late order")
    active = visible[visible.window!="train"].reset_index(drop=True)
    check(active.t.equals(raw.t),"order mismatch")
    ref = pd.read_csv(ROOT/"locked/training.csv").set_index(["clock","start"])
    train = visible.merge(y,on="t",validate="1:1").sort_values("t")
    check(len(train)==len(y) and y.t.max()+37*M<=DATES[-2]-DAY and
          y[["fast","slow"]].isin([-1,0,1]).all().all(),"training scope")
    fits = json.loads((ROOT/"locked/weights.json").read_text())
    expected = {(c,v) for c in ["14:50","15:50"] for v in DATES[:-1]}
    n = checked = same_sign = one = 0
    for row in fits:
        start,c = row["start"],row["clock"]
        expected.remove((c,start))
        part = train[(train.clock==c)&(train.t+37*M<=start-DAY)]
        actual = ref.loc[c,start]
        check(len(part)==actual.n and actual.last_end==part.t.max()+37*M and
              fingerprint(part[["t","fast","slow"]].to_numpy())==actual.labels_sha256,"fold digest")
        target = np.where(part.fast==part.slow,part.fast,0)
        check(sum(target==1)==actual.up and sum(target==-1)==actual.down and
              sum(target==0)==actual.neither,"fold classes")
        n += len(target)
        period = (raw.clock==c)&(raw.block==start)
        check(raw.loc[period,"t"].min()>=start,"test start")
        for name,columns in (("W",FULL),("P",HEAD)):
            x = part[columns].to_numpy()
            fitted = estimate(x,target==1,target==-1)
            checkfit,score = fit(x,target)
            for k,u in zip(["mean","sd","up","down"],checkfit,strict=True):
                np.testing.assert_allclose(row[name][k],fitted[k],rtol=1e-8,atol=1e-9)
                np.testing.assert_allclose(row[name][k],u,rtol=1e-8,atol=1e-9)
            tests = [(name,active,raw)]
            if name=="W":
                tests.append(("R",refresh,refresh))
            for code,observed,stored in tests:
                z = observed.loc[period,columns].to_numpy()
                check(np.isfinite(z).all(),"replay roster must be complete")
                scores = np.array([points(z,fitted),score(z)])
                deltas = abs(scores-stored.loc[period,code+"_score"].to_numpy())
                sign = np.sign(scores)==stored.loc[period,code].to_numpy()
                check(sign.all() and deltas.max()<=1,"recomputed score or side")
                one += int((deltas!=0).sum())
                same_sign += int(sign.sum())
                checked += len(z)
    check(not expected and checked==len(raw)*3,"same forecast scope")
    record = dict(unique_training_rows=len(y),training_rows_with_reuse=n,
                  clock_folds=len(fits),distinct_scores=checked,matched_signs_two_optimizers=same_sign,
                  nonidentical_rounded_scores=one,errors=0)
    dump(record,report)
    print(record)


if __name__=="__main__":
    {"extract":extract,"check":verify_replay}[sys.argv[1]](*map(Path,sys.argv[2:]))
