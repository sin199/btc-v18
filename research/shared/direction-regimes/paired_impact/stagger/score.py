"""Score only the precommitted K/L/R schedules. Both arms of the older fit are reused as-is."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from onset_clock.features import SIMPLE
from ..base import HERE,OLD,previous,check,save,dump,LAGS,MAIN,calendar,SPLIT
from ..grade import points,paired,ceilings,summarize,KEY
from ..audit_model import verify
from .lock import HERE as LOCAL,CLOCKS

NAMES = ["O",*SIMPLE]


def source(prices):
    verify("STAGGER","STAGGER_EVENTS","RESULTS")
    previous("market/quotes.csv.gz","market/quality.csv.gz","settlements.csv")
    selected = pd.read_csv(LOCAL/"locked/selected.csv")
    k = set(selected.loc[selected.clock=="K","t"])
    def load(path):
        ref = pd.read_csv(OLD/"market"/path)
        new = pd.read_csv(prices/path)
        check(set(new.t)==set(selected.t)-k,"unpriced new calls")
        return pd.concat([ref[ref.t.isin(k)],new],ignore_index=True)
    q = load("quotes.csv.gz")
    quality = load("quality.csv.gz")
    check(set(q.lag)==set(LAGS) and q.groupby("t").size().eq(5).all() and
          not q.duplicated(["t","lag"]).any(),"price keys")
    calls = selected.rename(columns={"direction":"O"}).melt(
        id_vars=["window","clock","t"],value_vars=NAMES,var_name="method",value_name="d")
    joint = calls.merge(quality[["t","flag"]],on="t",validate="m:1").merge(q,on="t")
    check(len(joint)==len(selected)*5*len(NAMES),"unmatched call")
    return joint.assign(issued=True)


def monthly(pair):
    keep = [c for c in pair.columns if c not in KEY+["t","month","truth_180","truth_360","issued","d"]]
    g = pair.groupby(KEY+["month"])[keep].sum()
    blocks = []
    for win in SPLIT:
        idx = pd.MultiIndex.from_product([[win],CLOCKS,NAMES,calendar(win)],names=g.index.names)
        blocks.append(g.reindex(idx,fill_value=0).reset_index())
    result = pd.concat(blocks,ignore_index=True)
    orig = pd.read_csv(HERE/"results/monthly.csv")
    for tag in ["O","long","short","move15","fade15"]:
        expected = orig[(orig.clock=="K")&(orig.method==tag)].sort_values("month",ignore_index=True)
        got = result[(result.clock=="K")&(result.method==tag)].sort_values("month",ignore_index=True)
        pd.testing.assert_frame_equal(got,expected[got.columns],check_dtype=False,
                                      check_exact=False,atol=1e-9,rtol=1e-11)
    return result


def intervals(month):
    g = month[month.window=="primary"]
    idx = np.random.Generator(np.random.PCG64(28122621)).integers(0,18,(20000,18))
    weight = np.stack([(idx==i).sum(1) for i in range(18)],axis=1)
    def totals(method,clock,key):
        data = g[(g.clock==clock)&(g.method==method)].set_index("month").loc[calendar("primary")]
        observed = data[key].sum()/data.n.sum()
        n = weight@data.n.to_numpy()
        sums = weight@data[key].to_numpy()
        return observed,sums/np.where(n>0,n,np.nan)
    rows = []
    for metric in ("right_180","right_360","both_early"):
        model,draw = totals("O","L",metric)
        for peer in (["K","best_simple"] if metric!="both_early" else ["K"]):
            if peer=="K":
                ref,boot = totals("O","K",metric)
                label = peer
            else:
                results = [totals(k,"L",metric) for k in SIMPLE]
                ref = max(x for x,z in results)
                boot = np.maximum.reduce([z for x,z in results])
                label = "|".join(k for k,(x,z) in zip(SIMPLE,results,strict=True) if x==ref)
            diff = draw-boot
            ok = np.isfinite(diff)
            lo,hi = np.quantile(diff,[.005,.995]) if ok.all() else (np.nan,np.nan)
            rows.append(dict(metric=metric,reference=peer,best=label,L=model,ref=ref,
                       difference=model-ref,lower=lo,upper=hi,empty=int(sum(~ok))))
    return pd.DataFrame(rows)


def gate(table,ci):
    g = table[(table["mode"]=="first")&(table.clock=="L")&(table.window=="primary")&
              table.lag.isin(MAIN)&(table.method=="O")]
    wave = pd.read_csv(LOCAL/"misses/events.csv")
    w = wave[(wave.window=="primary")&(wave.clock=="L")&(wave.edge==0)&(wave.group=="all")]
    check(len(g)==6 and len(ci)==5 and len(w)==2,"gate dimensions")
    checks = dict(frequency=bool(np.all(g.n>=np.where(g.group=="all",360,90))),
                  direction=bool((g.right*10>=7*g.n).all()),
                  intervals=bool((ci.lower>0).all() and (ci["empty"]==0).all()),
                  waves=bool((w.aligned>w.K_aligned).all()))
    return dict(checks=checks,passes_all=all(checks.values()),simulation_only=True)


def attr(first):
    """Do not condition a direction return on the existence of a future wave."""
    used = first[(first.method=="O")&first.lag.isin(MAIN)].copy()
    merged = used.merge(pd.read_csv(LOCAL/"locked/selected.csv")[["t","outside","distance","fade15"]],
                        on="t",validate="m:1")
    signed = merged.assign(opposed=merged.d!=merged.fade15,clipped=merged.outside>0,
                           better=merged.d.ne(merged.fade15)&merged.right,
                           worse=(~merged.right)&(merged.fade15*merged.truth==1))
    by = ["window","clock","lag"]
    basic = signed.groupby(by)[["n","right","opposed","clipped","better","worse","pre_move",
           "early","fast","no_touch","tie","first_correct","first_opposite","flag","flat","missing"]].sum()
    return basic.reset_index()


def run(market,dest):
    joined = source(market)
    first = points(joined,"first").sort_values(KEY+["lag","t"],ignore_index=True)
    aggr = points(joined,"aggressive")
    summary = pd.concat([summarize(first),summarize(aggr)],ignore_index=True)
    pair = paired(first)
    month = monthly(pair)
    ci = intervals(month)
    decision = gate(summary,ci)
    dest.mkdir(exist_ok=False,parents=True)
    key = KEY+["t","lag","d","right","early","pre_move","truth","priced","funded","positive",
                "stress_positive","net_bp","stress_bp"]
    for name,data in [("ledger.csv.gz",first[key]),("monthly.csv",month),("summary.csv",summary),
                      ("ceilings.csv",ceilings(pair)),("intervals.csv",ci),("signals.csv",attr(first))]:
        save(data,dest/name)
    dump(decision,dest/"decision.json")
    print(pd.read_csv(dest/"signals.csv").to_string(index=False))
    print(ci.to_string(index=False))
    print(decision)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
