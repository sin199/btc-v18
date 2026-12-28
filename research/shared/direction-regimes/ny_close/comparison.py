"""Paired differences on calendar slots. Re-select the strongest control inside each draw."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from .design import ARMS, MAIN, save, check, verify

DRAWS = 20_000
SEED = 21450
SCORES = ("right","first_correct","lead")


def weight(months):
    rand = np.random.Generator(np.random.PCG64(SEED))
    years = rand.integers(0,months,(DRAWS,months))
    return np.eye(months,dtype=int)[years].sum(1)


def interval(point,sample):
    lo,hi = np.quantile(sample,[0.025,0.975],method="linear")
    return dict(estimate=point,low=lo,high=hi)


def compare(group,window,lag):
    main = group[(group.clock=="15:50")&(group.method=="W")].set_index("t")
    check(main.index.is_unique,"one W per day")
    main.index = main.index//86400000
    check(main.index.is_unique,"duplicate local days")
    names = list(ARMS[1:])+["coin"]
    arms = {"W":main}
    if lag==390:
        names = ["W"]
        arms["R"] = group[(group.clock=="15:50")&(group.method=="R")].set_index("t")
        arms["R"].index = arms["R"].index//86400000
        source = "R"
    else:
        for name in ARMS[1:]:
            arms[name] = group[(group.clock=="15:50")&(group.method==name)].set_index("t")
        arms["earlier_clock"] = group[(group.clock=="14:50")&(group.method=="W")].set_index("t")
        for code,df in arms.items():
            if code!="W":
                df.index = df.index//86400000
        source = "W"
    for df in arms.values():
        check(df.index.equals(main.index) and df.month.equals(main.month),"paired date")
    N = len(main)
    k = {"primary":30,"recent":6}[window]
    weights = weight(k)
    base = main.groupby("month").size()
    check(len(base)==k,"missing month")
    denominator = weights@base.to_numpy()
    out = []
    for metric in SCORES:
        fields = pd.DataFrame({name:x[metric].astype(int) for name,x in arms.items()})
        if lag!=390:
            measurable = {"right":main.truth!=0,"first_correct":main.decisive,
                          "lead":main.available_lead}
            fields["coin"] = .5*measurable[metric].astype(int)
        sums = fields.groupby(main.month).sum()
        rates = fields.mean()
        dist = pd.DataFrame((weights@sums.to_numpy())/denominator[:,None],columns=sums.columns)
        fixed = list(names)
        if lag!=390:
            fixed += ["earlier_clock","best_same","best_including_clock"]
            for policy,choices in [("best_same",names),("best_including_clock",names+["earlier_clock"])]:
                rates[policy] = rates[choices].max()
                dist[policy] = dist[choices].max(axis=1)
        key = dict(window=window,lag=lag,metric=metric,source=source,slots=N)
        out.append(dict(**key,reference="level",common=N,
                        gain_on_common=rates[source],**interval(rates[source],dist[source])))
        for name in fixed:
            if name.startswith("best"):
                common = None
                diff = None
            else:
                mask = arms[source].issued.copy()
                if name!="coin":
                    mask &= arms[name].issued
                common = int(mask.sum())
                diff = (fields.loc[mask,source]-fields.loc[mask,name]).mean()
            out.append(dict(**key,reference=name,common=common,gain_on_common=diff,
                        **interval(rates[source]-rates[name],dist[source]-dist[name])))
    return out


def run(folder,dest):
    verify("SCORE_CODE")
    ledger = pd.read_csv(folder/"ledger.csv.gz")
    items = []
    for (window,lag),g in ledger[ledger.lag.isin([*MAIN,390])].groupby(["window","lag"]):
        items.extend(compare(g,window,lag))
    table = pd.DataFrame(items)
    check(len(table)==144 and not table.duplicated(["window","lag","metric","reference"]).any(),
          "comparison count")
    save(table,dest)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
