"""Fresh timing, fixed signs. Never restrict the denominator to realised touches."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from ..base import check, save, dump, MAIN, previous
from ..grade import points
from ..early.evaluate import mark, summarize, paired, totals, months
from ..early.waves import episodes
from ..selector.waves import match
from ..independent import verify_files
from .ranking import ROOT, D

ARMS = ["N","S","F","NF","NO"]
WINDOWS = ["primary","recent"]
VALUES = ["first_correct_180","first_correct_360","both_lead"]


def calls():
    verify_files(ROOT,"LOCK")
    r = pd.read_csv(ROOT/"locked/roster.csv")
    rows = []
    for m in ARMS:
        v = r[r["take_"+m[0]]]
        rows.append(v[["window","t"]].assign(method=m, d=v[m[-1]], clock="K", issued=True))
    z = pd.concat(rows,ignore_index=True)
    check(z.groupby("method").t.diff().dropna().ge(3600000).all(), "overlaps")
    return z


def calendar(both):
    fields = ["n","longs","shorts","first_correct_180","first_correct_360",
              "right_180","right_360","both_right","both_lead","both_early","both_first_correct"]
    rows = []
    for win in WINDOWS:
        idx = pd.MultiIndex.from_product([ARMS,months(win)],names=["method","month"])
        unit = both[both.window==win].groupby(["method","month"])[fields].sum()
        rows.append(unit.reindex(idx,fill_value=0).reset_index().assign(window=win))
    return pd.concat(rows, ignore_index=True)


def compare(table):
    rng = np.random.Generator(np.random.PCG64(28122625))
    drawn = rng.integers(0,30,size=(20000,30))
    counts = np.vstack([np.ones(30,dtype=int), np.apply_along_axis(np.bincount,1,drawn,minlength=30)])
    rates = {}
    for m in ["N","S","F"]:
        g = table[(table.window=="primary") & (table.method==m)].set_index("month").loc[months("primary")]
        num = counts @ g[VALUES].to_numpy(np.int64)
        den = counts @ g.n.to_numpy(np.int64)
        rates[m] = num/np.where(den>0,den,np.nan)[:,None]
    rows = []
    for m in ["S","F"]:
        for i, key in enumerate(VALUES):
            diff = rates["N"][:,i]-rates[m][:,i]
            empty = np.isnan(diff[1:]).sum()
            a,b = (np.nan,np.nan) if empty else np.quantile(diff[1:], [.05/12, 1-.05/12])
            rows.append(dict(metric=key,reference=m,N=rates["N"][0,i],control=rates[m][0,i],
                             delta=diff[0],lower=a,upper=b,empty=empty))
    return pd.DataFrame(rows)


def wave_counts(issued):
    wave = episodes()
    rows = []
    for w in WINDOWS:
        ev = wave.loc[wave.window==w]
        y = ev.side.to_numpy()
        for lag in MAIN:
            for edge in [0,59]:
                for m in ARMS:
                    q = issued[(issued.method==m) & (issued.window==w)]
                    t,d = match(ev.touch.to_numpy(), q.t.to_numpy(), q.d.to_numpy(), lag, edge)
                    for name,use in [("all",y!=0),("up",y==1),("down",y==-1)]:
                        signs = d[use]*y[use]
                        n,ok,bad,none = len(signs),sum(signs==1),sum(signs==-1),sum(t[use]<0)
                        rows.append(dict(window=w,lag=lag,edge=edge,method=m,group=name,
                            total=n,aligned=ok,opposite=bad,absent=none,no_direction=n-ok-bad-none,
                            missed=n-ok,recall=ok/n))
    return pd.DataFrame(rows)


def turnover(frame):
    rows = []
    for (w,k),g in frame.groupby(["window","lag"]):
        a,b = [g[g.method==m].set_index("t") for m in ["N","S"]]
        keys = a.index.intersection(b.index)
        x,y = [u.loc[keys].drop(columns=["method"]) for u in [a,b]]
        pd.testing.assert_frame_equal(x,y,check_exact=True)
        for group,part in [("common",x),("new",a.drop(keys)),("removed",b.drop(keys))]:
            rows.append(dict(window=w,lag=k,group=group,n=len(part),longs=int(part.longs.sum()),
                first_correct=int(part.first_correct.sum()), first_opposite=int(part.first_opposite.sum()),
                decisive=int(part.decisive.sum()), lead=int(part.lead.sum()), early=int(part.early.sum()),
                right=int(part.right.sum()), priced=int(part.priced.sum()), net_bp=part.net_bp.mean()))
    return pd.DataFrame(rows)


def verdict(summary, freq, waves, intervals):
    q = summary.query("window=='primary' and method=='N' and mode=='first'")
    w = waves.query("window=='primary' and group=='all'").pivot(index=["lag","edge"], columns="method",values="aligned")
    a,b = [freq[(freq.method==m)&(freq.window=="primary")].iloc[0] for m in ("N","S")]
    check(len(q)==6 and len(w)==4 and len(intervals)==6,"decision dimensions")
    tests = dict(frequency=bool((q.n>=np.where(q.group=="all",600,100)).all()),
                 accuracy=bool((q.right*10 >= q.n*7).all()), coverage=bool((w.N>=w.S).all()),
                 strict=bool(a.both_early*b.n>=b.both_early*a.n),
                 intervals=bool((intervals.lower>0).all() and not intervals["empty"].any()))
    return dict(simulation=True, passed=all(tests.values()), checks=tests,
                positive_lowers=int((intervals.lower>0).sum()))


def run(market,dest):
    previous("settlements.csv")
    issued = calls()
    prices = pd.read_csv(market/"quotes.csv.gz")
    check(set(prices.lag)==set(MAIN) and not prices.duplicated(["t","lag"]).any(), "unique quotes")
    quality = pd.read_csv(market/"quality.csv.gz")
    table = issued.merge(quality[["t","flag"]],on="t",validate="m:1").merge(prices,on="t")
    check(len(table)==2*len(issued) and set(table.t)==set(issued.t), "two quotes per alert")
    table = table.sort_values(["window","method","t","lag"],ignore_index=True)
    base, active = mark(table), points(table,"aggressive")
    summary = pd.concat([summarize(t) for t in [base,active]],ignore_index=True)
    monthly = calendar(paired(base))
    intervals = compare(monthly)
    freq = totals(monthly)
    waves = wave_counts(issued)
    for current,src in [(summary,D/"results/summary.csv"),(waves,D/"waves/counts.csv")]:
        index = [c for c in ["window","lag","method","mode","edge","group"] if c in current]
        def ref(df):
            return df.loc[df.method.isin(["S","F"]) & df.lag.isin(MAIN),
                          current.columns].sort_values(index,ignore_index=True)
        pd.testing.assert_frame_equal(ref(current),ref(pd.read_csv(src)),check_dtype=False,rtol=1e-12,atol=1e-10)
    decision = verdict(summary,freq,waves,intervals)
    dest.mkdir(exist_ok=False, parents=True)
    for name,df in [("ledger.csv.gz",base),("active.csv.gz",active),("summary.csv",summary),
                    ("monthly.csv",monthly),("frequency.csv",freq),("turnover.csv",turnover(base)),
                    ("waves.csv",waves),("intervals.csv",intervals)]:
        save(df,dest/name)
    dump(decision,dest/"decision.json")
    print(decision)


if __name__=="__main__":
    run(*map(Path, sys.argv[1:]))
