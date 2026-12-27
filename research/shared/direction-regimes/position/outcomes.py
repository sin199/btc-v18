"""Read only after the direction lock. Grade all forecasts on identical market observations."""
import numpy as np
import pandas as pd

from first_move.grade import measure
from first_move import train as parent
from premium.files import check, require_files
from premium.pace.parent import legacy
from spot.judgment import wave_responses
from .features import CONTROL
from .model import METHODS
from .source import ROOT, verify

LAGS = [180, 360]
ARMS = METHODS + CONTROL
KEY = ["window", "panel", "lag", "model"]
SIDES = {"all":0, "long":1, "short":-1}


def assemble():
    verify("PLAN","LOCK","SCORE_CODE")
    require_files("MARKET","H_CHECK","ARRIVAL_GRID")
    parent.verify("QUALITY_RESULTS")
    votes = pd.read_csv(ROOT/"locked/votes.csv.gz")
    flags = pd.read_csv(parent.ROOT/"quality/results/exposure.csv.gz")
    base = votes.merge(flags[["t","flag"]],on="t",how="left",validate="1:1")
    check(base.flag.notna().all(), "quality labels")
    _, h = legacy()
    p = pd.read_csv(ROOT.parent/"premium/market/quotes.csv.gz",float_precision="round_trip")
    grades = []
    for panel, q in (("H",h),("P",p)):
        rows = base[base.panel==panel].sort_values("t").reset_index(drop=True)
        for lag in LAGS:
            price = q[q.t.isin(rows.t)&(q.lag==lag)].sort_values("t").reset_index(drop=True)
            check(price.t.equals(rows.t) and (price.valid.eq(1)==(price.entry.gt(0)&price.end.gt(0))).all(),
                  "paired reference prices")
            for method in ARMS:
                z = measure(price,rows[method].to_numpy())
                z["model"] = method
                z[["window","panel","block","O","flag"]] = rows[["window","panel","block","O","flag"]]
                z["full"] = price.full
                z["funded"] = price.events
                z["changed"] = z.direction.ne(rows.O)
                grades.append(z)
    result = pd.concat(grades,ignore_index=True)
    by = result.groupby(["model","t"])
    check(by.size().eq(2).all() and by.direction.nunique().eq(1).all(), "one direction at both delays")
    for name in ("right","early","same"):
        result["both_"+name] = by[name].transform("all")
    result["month"] = pd.to_datetime(result.t,unit="ms").dt.strftime("%Y-%m")
    return votes, result


def market_coverage(g, ids, w):
    waves = w[w.window==ids["window"]].sort_values("touch")
    truth = waves.side.to_numpy()
    for sec in [0,59]:
        response = wave_responses(g.t.values, g.direction.values, np.ones(len(g),bool),
                                  ids["lag"], waves, sec)
        for name, d in SIDES.items():
            use = truth==d if d else truth!=0
            n = int(use.sum())
            same = int((use & (response==truth)).sum())
            wrong = int((use & (response==-truth)).sum())
            miss = int((use & (response==0)).sum())
            check(n==same+wrong+miss, "wave partition")
            yield dict(**ids, edge=sec, side=name, waves=n, hit=same, wrong=wrong, missing=miss, recall=same/n)


def delays(votes):
    grid = pd.read_csv(ROOT.parent/"premium/arrival/grid.csv.gz")
    seconds = np.arange(180,361)
    trace, totals = [], []
    for (window,panel), f in votes.groupby(["window","panel"]):
        f = f.sort_values("t")
        j = grid[grid.t.isin(f.t)].sort_values(["t","lag"])
        check(np.array_equal(j.t,np.repeat(f.t.values,len(seconds))) and
              np.array_equal(j.lag,np.tile(seconds,len(f))), "delay coverage")
        sign = np.where(j.entry.gt(0)&j.end.gt(0),np.sign(j.end-j.entry),0).reshape(len(f),-1)
        for name in METHODS:
            good = f[name].values[:,None]*sign>0
            count = good.sum(axis=0)
            ids = dict(window=window,panel=panel,model=name,n=len(f))
            trace.append(pd.DataFrame(dict(**ids,lag=seconds,right=count)))
            totals.append(dict(**ids,low=int(count.min()),high=int(count.max()),
                               both=int(sum(good[:,0]&good[:,-1])),
                               stable_right=int(good.all(1).sum()),stable_wrong=int((~good).all(1).sum()),
                               varying=int((good.any(1)&~good.all(1)).sum())))
    return pd.concat(trace,ignore_index=True),pd.DataFrame(totals)
