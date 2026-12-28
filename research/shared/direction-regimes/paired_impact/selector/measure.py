"""Two timing lists crossed with two pre-locked signs. Crossed signs never change a list."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..base import OLD,LAGS,SPLIT,calendar,save,dump,check,previous
from ..audit_model import verify
from ..independent import verify_files
from ..grade import KEY,BY,paired,points,summarize,ceilings
from ..stagger.lock import CLOCKS
from .choose import HOME,PRIOR

RULES = ("MM","MF","FM","FF")
SCORES = ("right_180","right_360","both_early")
KEYS = ["window","clock","t"]


def votes():
    verify_files(HOME,"CHOICES")
    base = pd.read_csv(HOME/"locked/roster.csv")
    parts = []
    for method in RULES:
        a,b = method
        tmp = base[base["take_"+a]]
        parts.append(tmp[KEYS+["kind"]].assign(method=method,d=tmp[b],issued=True))
    used = pd.concat(parts,ignore_index=True)
    check(not used.duplicated(["method","t"]).any(),"double counted candidate")
    return base,used


def source(extra):
    previous("market/quotes.csv.gz","market/quality.csv.gz","settlements.csv")
    verify("STAGGER_MARKET","STAGGER_RESULT","STAGGER")
    roster,chosen = votes()
    parts = [roster[roster.take_M&roster.clock.eq("K")],roster[roster.take_M&roster.clock.ne("K")],
             roster[~roster.take_M]]
    def get(path):
        tables = []
        for root,sub in zip([OLD/"market",PRIOR/"market",extra],parts,strict=True):
            data = pd.read_csv(root/path)
            selected = data[data.t.isin(sub.t)]
            check(set(selected.t)==set(sub.t),"unpriced series")
            tables.append(selected)
        return pd.concat(tables,ignore_index=True)
    q = get("quotes.csv.gz")
    quality = get("quality.csv.gz")
    check(q.groupby("t").size().eq(len(LAGS)).all() and set(q.lag)==set(LAGS) and
          not q.duplicated(["t","lag"]).any() and quality.t.is_unique,"quote keys")
    for endpoint,dt in [("entry",0),("end",1800)]:
        for suffix in ["","_buy","_sell"]:
            k = endpoint+suffix
            offset = q[k+"_ms"]-q.t-1000*(dt+q.lag)
            check(((q[k].eq(0)&q[k+"_ms"].eq(0))|((q[k]>0)&offset.between(0,9999))).all(),k)
    return chosen.merge(quality[["t","flag"]],on="t",validate="m:1").merge(q,on="t")


def monthly(g):
    keys = KEY+["month"]
    keep = [c for c in g if c not in keys+["t","d","issued","truth_180","truth_360"]]
    sums = g.groupby(keys)[keep].sum()
    out = []
    for w in SPLIT:
        grid = pd.MultiIndex.from_product([[w],CLOCKS,RULES,calendar(w)],names=keys)
        out.append(sums.reindex(grid,fill_value=0).reset_index())
    return pd.concat(out,ignore_index=True)


def attribution(by_month):
    # Read both paths from F timing/F direction to M timing/M direction.
    rows = []
    for (w,c),g in by_month.groupby(["window","clock"]):
        y = g.groupby("method")[["n",*SCORES]].sum()
        for column in SCORES:
            rate = y[column]/y.n
            total = rate.MM-rate.FF
            rows.append(dict(window=w,clock=c,metric=column,**rate.to_dict(),
                             timing_at_F=rate.MF-rate.FF,sign_at_M=rate.MM-rate.MF,
                             sign_at_F=rate.FM-rate.FF,timing_at_M=rate.MM-rate.FM,total=total))
    return pd.DataFrame(rows)


def intervals(by_month):
    focus = by_month[(by_month.window=="primary")&(by_month.clock=="L")]
    rng = np.random.Generator(np.random.PCG64(28122622))
    indices = rng.integers(0,18,(20000,18))
    weight = np.column_stack([(indices==i).sum(1) for i in range(18)])
    p = .05/12
    rows = []
    for column in SCORES:
        def series(m):
            v = focus[focus.method==m].set_index("month").loc[calendar("primary")]
            n = weight@v.n.to_numpy()
            ok = weight@v[column].to_numpy()
            return v[column].sum()/v.n.sum(),ok/np.where(n>0,n,np.nan)
        ref,sample = series("FF")
        for method in ("MF","MM"):
            rate,mock = series(method)
            diff = mock-sample
            empty = int((~np.isfinite(diff)).sum())
            lo,hi = np.quantile(diff,[p,1-p]) if not empty else (np.nan,np.nan)
            rows.append(dict(metric=column,method=method,reference="FF",rate=rate,ref=ref,
                             difference=rate-ref,lower=lo,upper=hi,empty=empty))
    return pd.DataFrame(rows)


def compare_older(ledger):
    old = pd.read_csv(PRIOR/"results/ledger.csv.gz")
    old = old[old.method.isin(["O","fade15"])].copy()
    old["method"] = old.method.map({"O":"MM","fade15":"MF"})
    key = KEY+["t","lag"]
    a = old.sort_values(key,ignore_index=True)
    b = ledger[ledger.method.isin(["MM","MF"])][old.columns].sort_values(key,ignore_index=True)
    pd.testing.assert_frame_equal(a,b,atol=1e-10,rtol=1e-12)
    return len(a)


def run(extra,dest):
    source_table = source(extra)
    first = points(source_table,"first").sort_values(BY+["t"],ignore_index=True)
    aggr = points(source_table,"aggressive").sort_values(BY+["t"],ignore_index=True)
    summary = pd.concat([summarize(first),summarize(aggr)],ignore_index=True)
    pair = paired(first)
    check(pair.groupby("method").size().to_dict()=={"MM":1655,"MF":1655,"FM":1650,"FF":1650},"rosters")
    by_month = monthly(pair)
    ci = intervals(by_month)
    v = pd.read_csv(HOME/"locked/roster.csv",usecols=["t","kind"])
    tagged = first.merge(v,on="t",validate="m:1")
    overlap = summarize(tagged[tagged.lag.isin([180,360])],BY+["kind"])
    matched = compare_older(first)
    minimal = summary[(summary["mode"]=="first")&(summary.clock=="L")&
                      (summary.window=="primary")&summary.lag.isin([180,360])]
    checks = {}
    for name in ("MM","FF"):
        g = minimal[minimal.method==name]
        check(len(g)==6 and len(ci)==6,"dimensions")
        checks[name] = dict(volume=bool((g.n>=np.where(g.group=="all",360,90)).all()),
                            direction=bool((10*g.right>=7*g.n).all()))
    evidence = dict(simulation_only=True,overlap_ledger_checks=matched,targets=checks,
                    positive_lower=int((ci.lower>0).sum()),
                    consistent_selection=bool((ci.lower>0).all() and ci["empty"].eq(0).all()))
    dest.mkdir(exist_ok=False,parents=True)
    fields = KEY+["t","lag","d","right","early","pre_move","truth","priced","funded","positive",
                  "stress_positive","net_bp","stress_bp","first_correct","first_opposite","missing","flat"]
    for name,tab in [("summary.csv",summary),("monthly.csv",by_month),("decomposition.csv",attribution(by_month)),
                     ("signals.csv",overlap),("intervals.csv",ci),("ceilings.csv",ceilings(pair)),
                     ("ledger.csv.gz",first[fields])]:
        save(tab,dest/name)
    dump(evidence,dest/"evidence.json")
    print(minimal[["method","lag","group","n","right","accuracy","early","net_bp"]].to_string(index=False))
    print(ci.to_string(index=False))
    print(evidence)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
