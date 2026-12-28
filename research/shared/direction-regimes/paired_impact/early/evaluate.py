"""Full-denominator directional study. No conditioning on whether price eventually moved."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from ..base import OLD, LAGS, MAIN, check, previous, dump, save
from ..grade import points, COSTS, COUNTS
from ..independent import verify_files
from .learn import ROOT, PHASE, SIMPLE
from .waves import alerts, METHODS

ID = ["window","method","t"]
GROUP = ["window","method","mode","lag","group"]
PATH = ["first_correct","first_opposite","decisive","no_entry","tie","no_touch","pre_move","fast",
        "lead","early","right_after_opposite","first_then_wrong","lead_then_wrong"]
PAIR = ["right","positive","stress_positive","lead","early","first_correct","first_opposite",
        "decisive","pre_move","tie","no_touch","missing","flat","funded","priced","net_bp","stress_bp"]
METRICS = ["both_lead","right_180","right_360"]


def months(w):
    a,b = PHASE[w]
    return pd.date_range(pd.Timestamp(a,unit="ms"),pd.Timestamp(b,unit="ms"),
                         freq="MS",inclusive="left").strftime("%Y-%m").tolist()


def prepare(market):
    selected = alerts()
    q = pd.read_csv(market/"quotes.csv.gz")
    grid = pd.read_csv(market/"quality.csv.gz")
    check(q.groupby("t").size().eq(5).all() and set(q.lag)==set(LAGS)
          and not q.duplicated(["t","lag"]).any() and set(q.t)==set(selected.t)==set(grid.t),
          "market mismatch")
    for code,delta in [("entry",0),("end",1800)]:
        for label in ["","_buy","_sell"]:
            name = code+label
            wait = q[name+"_ms"]-q.t-(q.lag+delta)*1000
            check((((q[name]==0)&(q[name+"_ms"]==0))|((q[name]>0)&wait.between(0,9999))).all(),name)
    data = selected.merge(grid[["t","flag"]],on="t",validate="m:1").merge(q,on="t")
    data["issued"] = True
    data["clock"] = "K"
    check(len(data)==len(selected)*len(LAGS),"missing row")
    return data.sort_values(ID+["lag"],ignore_index=True)


def mark(data):
    z = points(data,"first")
    z["hit_sec"] = data.hit_sec
    z["first_side"] = data.first_side
    z["no_entry"] = data.entry==0
    z["no_touch"] = (data.hit_sec<0)&~z.no_entry
    z["decisive"] = data.first_side.ne(0)&~z.no_entry
    z["lead"] = (data.pre_sec<0)&data.hit_sec.between(300,1799)&z.first_correct
    z["right_after_opposite"] = z.right & z.first_opposite
    z["first_then_wrong"] = z.first_correct & (z.truth*z.d==-1)
    z["lead_then_wrong"] = z.lead & (z.truth*z.d==-1)
    check((z.early==(z.lead&z.right)).all() and
          z[["no_entry","tie","no_touch","decisive"]].sum(axis=1).eq(1).all(),"onset partition")
    return z


def summarize(z):
    fields = COUNTS+([*PATH] if "lead" in z else [])
    groups = []
    for name,part in [("all",z),("long",z[z.d==1]),("short",z[z.d==-1])]:
        g = part.groupby(GROUP[:-1])
        stats = g[fields].sum().join(g[COSTS].mean()).reset_index().assign(group=name)
        stats["accuracy"] = stats.right/stats.n
        if "lead" in fields:
            stats["first_per_signal"] = stats.first_correct/stats.n
            stats["first_given_touch"] = stats.first_correct/stats.decisive.replace(0,np.nan)
            stats["lead_per_signal"] = stats.lead/stats.n
        groups.append(stats)
    return pd.concat(groups,ignore_index=True)


def paired(frame):
    def view(lag):
        s = frame[frame.lag==lag].set_index(ID+["d"])
        return s[PAIR].add_suffix("_"+str(lag))
    a,b = [view(k) for k in MAIN]
    check(a.index.equals(b.index),"same roster at both delays")
    out = a.join(b).reset_index()
    out["month"] = pd.to_datetime(out.t,unit="ms",utc=True).dt.strftime("%Y-%m")
    out["n"] = 1
    out["longs"] = out.d==1
    out["shorts"] = out.d==-1
    for k in ("right","lead","early","first_correct","decisive","positive","stress_positive"):
        out["both_"+k] = out[k+"_180"]&out[k+"_360"]
    for k in MAIN:
        out["long_ok_"+str(k)] = out.longs&out["right_"+str(k)]
        out["short_ok_"+str(k)] = out.shorts&out["right_"+str(k)]
    return out


def calendar(pairs):
    groups = []
    for w in PHASE:
        ordered = months(w)
        key = ["method","month"]
        idx = pd.MultiIndex.from_product([list(METHODS),ordered],names=key)
        table = pairs[pairs.window==w].drop(columns=["t","d","window"])
        unit = table.groupby(key).sum().reindex(idx,fill_value=0).reset_index().assign(window=w)
        # Monetary columns are totals for priced cases only. Leave unpriced totals undefined.
        for k in ["180","360"]:
            cols = ["net_bp_"+k,"stress_bp_"+k]
            unit.loc[unit["priced_"+k]==0,cols] = np.nan
        groups.append(unit)
    return pd.concat(groups,ignore_index=True)


def totals(monthly):
    rows = []
    for (w,m),g in monthly.groupby(["window","method"]):
        n = len(g)
        all_n = int(g.n.sum())
        low = np.minimum(g.right_180,g.right_360)
        stats = dict(window=w,method=m,months=n,n=all_n,per_month=all_n/n,
           minimum=int(g.n.min()),maximum=int(g.n.max()),median=float(g.n.median()),
           empty=int((g.n==0).sum()),at_least_20=int((g.n>=20).sum()),
           both_70=int(((10*low>=7*g.n)&(g.n>0)).sum()),
           both_70_and_20=int(((10*low>=7*g.n)&(g.n>=20)).sum()))
        fields = [k for k in g.columns if k.startswith("both_")]
        rows.append(dict(**stats,**{k:int(g[k].sum()) for k in fields}))
    return pd.DataFrame(rows)


def compare(monthly):
    frame = monthly[monthly.window=="primary"]
    seq = months("primary")
    check(len(seq)==30,"primary months")
    rng = np.random.Generator(np.random.PCG64(28122624))
    pos = rng.integers(0,30,(20000,30))
    counts = np.column_stack([(pos==k).sum(1) for k in range(30)])
    weights = np.vstack([np.ones(30,np.int64),counts])
    rows = []
    for c in METRICS:
        rates = {}
        for m in METHODS:
            f = frame[frame.method==m].set_index("month").loc[seq]
            denom = weights@f.n.to_numpy()
            rates[m] = (weights@f[c].to_numpy())/np.where(denom>0,denom,np.nan)
        base = np.array([rates[k] for k in SIMPLE])
        best = np.max(base,axis=0)
        label = "+".join(name for name in SIMPLE if rates[name][0]==best[0])
        for method in ["O","F","SO","best"]:
            ref = best if method=="best" else rates[method]
            delta = rates["S"]-ref
            empty = int((~np.isfinite(delta[1:])).sum())
            alpha = .05/24
            lo,hi = (np.nan,np.nan) if empty else np.quantile(delta[1:],[alpha,1-alpha])
            rows.append(dict(metric=c,reference=method,rule=label if method=="best" else method,
                    rate=rates["S"][0],control=ref[0],diff=delta[0],lower=lo,upper=hi,empty=empty))
    return pd.DataFrame(rows)


def crossed(z):
    part = z[z.lag.isin(MAIN)].copy()
    rows = []
    for w in PHASE:
        for lag in MAIN:
            t = part[(part.window==w)&(part.lag==lag)]
            for a,b in [("S","SO"),("O","OS"),("S","fade15")]:
                one = t[t.method==a].set_index("t")
                two = t[t.method==b].set_index("t")
                check(one.index.equals(two.index),"time mismatch")
                for field in ("right","lead","first_correct","early"):
                    rows.append(dict(window=w,lag=lag,lhs=a,rhs=b,metric=field,n=len(one),
                        different=int((one.d!=two.d).sum()),
                        both=int((one[field]&two[field]).sum()),
                        gained=int((one[field]&~two[field]).sum()),
                        lost=int((~one[field]&two[field]).sum()),
                        neither=int((~one[field]&~two[field]).sum())))
    return pd.DataFrame(rows)


def restore_old(table):
    previous("results/summary.csv")
    old = pd.read_csv(OLD/"results/summary.csv")
    old = old[(old.method=="K")&(old.used==1)].copy()
    put = table[table.method=="O"].copy()
    # First hits in the former table included empty opens under "no touch"; O has none.
    check(not put.loc[put["mode"]=="first","missing"].any(),"unexpected O coverage")
    common = [c for c in old if c in put and c!="method"]
    by = ["window","mode","lag","group"]
    pd.testing.assert_frame_equal(put[common].sort_values(by,ignore_index=True),
        old[common].sort_values(by,ignore_index=True),check_dtype=False,atol=1e-10,rtol=1e-12)
    return len(put)


def verdict(report,summary,stats,waves):
    q = summary[(summary.window=="primary")&(summary["mode"]=="first")&
                (summary.method=="S")&summary.lag.isin(MAIN)]
    both = stats[stats.window=="primary"].set_index("method")
    started = waves[(waves.window=="primary")&(waves.group=="all")].pivot(
                  index=["lag","edge"],columns="method",values="aligned")
    check(len(q)==6 and len(started)==4 and len(report)==12,"decision dimensions")
    criteria = dict(count=bool((q.n>=np.where(q.group=="all",600,100)).all()),
      half_hour=bool((q.right*10>=q.n*7).all()),
      earlier=bool(both.loc["S","both_lead"]*both.loc["O","n"]>=both.loc["O","both_lead"]*both.loc["S","n"]),
      strict=bool(both.loc["S","both_early"]*both.loc["O","n"]>=both.loc["O","both_early"]*both.loc["S","n"]),
      coverage=bool((started.S>=started.O).all()),
      consistent=bool((report.lower>0).all() and not report["empty"].any()))
    return dict(simulation=True,checks=criteria,passed=all(criteria.values()),
                lower_above_zero=int((report.lower>0).sum()),comparisons=len(report))


def run(market,waves,dest):
    previous("settlements.csv")
    data = prepare(market)
    first = mark(data)
    active = points(data,"aggressive")
    summary = pd.concat([summarize(first),summarize(active)],ignore_index=True)
    pairs = paired(first)
    monthly = calendar(pairs)
    freq = totals(monthly)
    evidence = compare(monthly)
    v = verdict(evidence,summary,freq,pd.read_csv(waves/"counts.csv"))
    v["old_checks"] = restore_old(summary)
    dest.mkdir(parents=True,exist_ok=False)
    for name,table in [("ledger.csv.gz",first),("aggressive.csv.gz",active),("monthly.csv",monthly),
            ("frequency.csv",freq),("summary.csv",summary),("intervals.csv",evidence),
            ("switches.csv",crossed(first))]:
        save(table,dest/name)
    dump(v,dest/"decision.json")
    print(summary[(summary.method.isin(["S","O","F","SO"]))&(summary.lag.isin(MAIN))&
           (summary.group=="all")&(summary["mode"]=="first")][["window","method","lag","n","right",
           "first_correct","first_opposite","lead","early","net_bp"]].to_string(index=False))
    print(v)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
