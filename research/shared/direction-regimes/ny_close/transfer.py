"""Retrospective portability test only. No new forecasts or model tuning."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from paired_impact.base import previous
from paired_impact.independent import verify_files

from .design import ROOT, BEFORE, inputs, verify, save, dump, check
from .filter_file import screens
from .envelope import GOALS

LEGACY = ROOT.parent/"onset_clock"
EARLY = BEFORE/"early"
PERIODS = {"primary":("2023-12","2026-06"),"recent":("2026-06","2026-12")}


def read_market(home):
    q = pd.read_csv(home/"market/quotes.csv.gz")
    quality = pd.read_csv(home/"market/quality.csv.gz")
    return join(q,quality)


def join(quotes,quality):
    cols = ["t","lag","entry","end","pre_sec","first_side","hit_sec"]
    q = quotes[cols].rename(columns={"end":"exit_price"})
    g = quality[["t","mismatches","flag","day_difference"]]
    check(not q.duplicated(["t","lag"]).any() and g.t.is_unique,"repeated price")
    return q.merge(g,on="t",validate="m:1")


def counts(rows,market):
    z = rows.merge(market,on=["t","lag"],how="left",validate="m:1")
    check(len(rows)==len(z) and not z.isna().any().any(),"unverified quote")
    goals = {}
    valid = (z.exit_price>0)&(z.entry>0)
    goals["end"] = valid&((z.exit_price-z.entry)*z.d>0)
    goals["range_end"] = goals["end"]
    goals["touch"] = (z.entry>0)&(z.d==z.first_side)
    goals["advance"] = goals["touch"]&(z.pre_sec<0)&z.hit_sec.between(300,1799)
    frames = []
    for key,actual in goals.items():
        upper = z[key]==1
        local = z.mismatches>0
        stressed = upper|local
        frame = z[["window","clock","lag","method","t","d","unknown","flag"]].assign(
            metric=key,local=local,observed=actual,possible=upper,adjusted=stressed,
            any_flag=stressed|(z.flag>0),exceed=actual&~upper,violation=actual&~stressed)
        frames.append(frame[z[key]>=0])
    values = pd.concat(frames,ignore_index=True)
    pieces = []
    for group,mask in [("all",values.d!=0),("long",values.d==1),("short",values.d==-1)]:
        names = ["window","clock","method","lag","metric"]
        unit = values[mask].groupby(names)
        flat = unit[["observed","possible","local","adjusted","unknown",
                     "flag","any_flag","exceed","violation"]].sum()
        flat["n"] = unit.size()
        flat["max_keep"] = np.minimum(flat.n,10*flat.adjusted//7)
        flat["slack"] = flat.adjusted-flat.observed
        flat["gap_to_70"] = ((7*flat.n+9)//10-flat.adjusted).clip(lower=0)
        pieces.append(flat.reset_index().assign(group=group))
    summary = pd.concat(pieces,ignore_index=True)
    issues = values[values.exceed|values.local]
    return summary,issues


def compare(stats,checked):
    names = ["window","clock","method","lag","group","metric"]
    x = stats.set_index(names)[["n","upper","unknown","max_keep"]].sort_index()
    y = checked.set_index(names)[["n","possible","unknown","max_keep"]].sort_index()
    check(x.index.equals(y.index),"screen groups")
    check(np.array_equal(x.to_numpy()[:,:3],y.to_numpy()[:,:3]),"unaltered ceilings")
    check((y.max_keep>=x.max_keep).all(),"mismatch adjustment")


def history():
    previous("locked/selected.csv","market/quality.csv.gz","market/quotes.csv.gz")
    verify_files(EARLY,"LOCK")
    verify_files(EARLY,"MARKET")
    old = pd.read_csv(LEGACY/"locked/selected.csv").rename(columns={"clock":"method","direction":"d"})
    early = pd.read_csv(EARLY/"locked/roster.csv.gz")
    cols = ["window","t","d"]
    original = early.loc[early.take_O,["window","t","O"]].rename(columns={"O":"d"})
    pd.testing.assert_frame_equal(original.reset_index(drop=True),
                                  old.loc[old.method=="K",cols].reset_index(drop=True),check_exact=True)
    more = []
    for method in ("S","F"):
        g = early.loc[early["take_"+method],["window","t",method]].rename(columns={method:"d"})
        more.append(g.assign(method=method))
    union = pd.concat([old,*more],ignore_index=True)
    check(set(union.method)==set("CHKVSF") and union.d.abs().eq(1).all(),"directions")
    return union


def vintage(source,dest):
    verify("TRANSFER_CODE","FILTER_CODE","LOCK")
    p,_ = inputs(source)
    registry = history()
    panes,errors,top,all_labels = [],[],[],[]
    old,extra = read_market(LEGACY),read_market(EARLY)
    for win,(start,end) in PERIODS.items():
        active = registry.loc[registry.window==win,["method","t","d"]]
        rows,total,checks = screens(p,active,start,end,lags=(180,210,270,360,390))
        all_labels.append(rows)
        top.append(checks.assign(window=win))
        pieces = []
        for mask,prices in [(rows.method.isin(["C","H","K","V"]),old),
                            (rows.method.isin(["S","F"]),extra)]:
            part,issues = counts(rows[mask],prices)
            pieces.append(part)
            errors.append(issues)
        detail = pd.concat(pieces,ignore_index=True)
        compare(total,detail)
        panes.append(detail.assign(window=win))
    pairs = pd.concat(all_labels,ignore_index=True)
    tab = pd.concat(panes,ignore_index=True)
    flagged = pd.concat(errors,ignore_index=True)
    primary = tab[tab.lag.isin([180,360])&(tab.group=="all")]
    issued = len(registry)
    report = dict(policies=6,issued=issued,times=registry.t.nunique(),date_lags=len(pairs),
                  unique_quotes=len(pairs.drop_duplicates(["t","lag"])),metrics=len(tab),
                  exceptions=len(flagged),raw_exceeded=int(tab.loc[tab.group=="all","exceed"].sum()),
                  remaining_violations=int(tab.loc[tab.group=="all","violation"].sum()),
                  primary_adjusted_gap=int(primary.violation.sum()))
    dest.mkdir(exist_ok=False)
    for name,frame in [("policies.csv",pd.concat(top,ignore_index=True)),("summary.csv",tab),
                       ("affected.csv.gz",flagged)]:
        save(frame,dest/name)
    dump(report,dest/"verification.json")
    print(report)


def current(market,dest):
    verify("SCREEN","SCREEN_CHECK","TRANSFER_CODE","PRICE_CHECK")
    q = join(pd.read_csv(market/"quotes.csv.gz"),pd.read_csv(market/"quality.csv"))
    rows = pd.read_csv(ROOT/"screen/ceilings.csv.gz")
    observed,issues = counts(rows,q)
    compare(pd.read_csv(ROOT/"screen/summary.csv"),observed)
    unique = rows.drop_duplicates(["t","lag"])
    all_rows = observed[observed.group=="all"]
    totals = dict(calendar_points=unique.t.nunique(),pairs=len(unique),rows=len(rows),checks=len(observed),
                  affected=len(issues),raw_exceeded=int(all_rows.exceed.sum()),
                  remaining_violations=int(all_rows.violation.sum()))
    dest.mkdir(exist_ok=False)
    save(observed,dest/"summary.csv")
    save(issues,dest/"affected.csv.gz")
    dump(totals,dest/"verification.json")
    print(totals)


if __name__=="__main__":
    {"vintage":vintage,"current":current}[sys.argv[1]](*map(Path,sys.argv[2:]))
