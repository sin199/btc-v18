"""Evaluate the locked signs. All plans except G keep every opportunity in the denominator."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from onset_clock.measurement import cash
from .audit_model import verify
from .base import (check, save, dump, previous, HERE, OLD, LAGS, MAIN,
                   calendar, SPLIT, cohort, CUT)
from .predict import METHODS, SIMPLE

KEY = ["window","clock","method"]
BY = KEY+["mode","lag"]
COSTS = ["gross_bp","funding_bp","net_bp","stress_bp","boundary_net_bp"]
COUNTS = ["n","longs","shorts","zero","right","missing","flat","priced","funded",
          "event_tied","time_changed","positive","stress_positive","flag","gap_path"]
PATH = ["early","pre_move","fast","tie","no_touch","first_correct","first_opposite"]


def calls():
    verify("SOURCES","MODEL","LOCK")
    raw = pd.read_csv(HERE/"locked/votes.csv.gz")
    ref = cohort()
    cols = ["clock","t","O"]
    check(raw[cols].equals(ref[ref.t>=CUT][cols].reset_index(drop=True)), "changed cohort")
    df = raw.melt(id_vars=["window","clock","t"],value_vars=METHODS,
                  var_name="method",value_name="d")
    check(df.d.isin([-1,0,1]).all(), "sign domain")
    return df.assign(issued=(df.method!="G")|(df.d!=0))


def points(df,mode):
    d = df.d.to_numpy()
    buy = d==1
    def quote(key):
        if mode=="first":
            return df[key].to_numpy(),df[key+"_ms"].to_numpy()
        take = buy if key=="entry" else ~buy
        return [np.where(d==0,0,np.where(take,df[key+"_buy"+s],df[key+"_sell"+s]))
                for s in ("","_ms")]
    x,a = quote("entry")
    y,b = quote("end")
    missing = (x==0)|(y==0)
    truth = np.where(missing,0,np.sign(y-x))
    correct = d*truth==1
    z = df[KEY+["t","lag","d","issued","flag","gap_path"]].copy()
    z["mode"] = mode
    z = z.assign(entry=x,end=y,entry_ms=a,end_ms=b,truth=truth,right=correct,
                 missing=missing,flat=(~missing)&(x==y),n=1,longs=d==1,shorts=d==-1,zero=d==0)
    if mode=="first":
        pre,h,f = [df[k].to_numpy() for k in ("pre_sec","hit_sec","first_side")]
        z = z.assign(early=(pre<0)&(h>=300)&(h<1800)&(d*f==1)&correct,pre_move=pre>=0,
                     fast=(h>=0)&(h<300),tie=(h>=0)&(f==0),no_touch=h<0,
                     first_correct=f*d==1,first_opposite=f*d==-1)
    return z.assign(**cash(x,y,a,b,d))


def score():
    f = calls()
    previous("market/quotes.csv.gz","market/quality.csv.gz","settlements.csv","results/monthly.csv")
    prices = pd.read_csv(OLD/"market/quotes.csv.gz")
    info = pd.read_csv(OLD/"market/quality.csv.gz")
    check(set(prices.lag)==set(LAGS) and not prices.duplicated(["t","lag"]).any(),"price keys")
    data = f.merge(info[["t","flag"]],on="t",validate="m:1").merge(prices,on="t")
    check(len(data)==len(f)*len(LAGS),"prices missing")
    for k in ["entry","end"]:
        for s in ["","_buy","_sell"]:
            dt = data[k+s+"_ms"]-data.t-1000*(data.lag+1800*(k=="end"))
            check(((data[k+s]==0)|dt.between(0,9999)).all(),"late print")
    return [points(data,x).sort_values(BY+["t"],ignore_index=True) for x in ("first","aggressive")]


def split(frame):
    yield "all",frame
    for label,sign in (("long",1),("short",-1)):
        yield label,frame.loc[frame.d==sign]


def summarize(frame,by=BY):
    keys = COUNTS+([x for x in PATH if x in frame])
    rows = []
    for side,g in split(frame.loc[frame.issued]):
        z = g.groupby(by,sort=True)
        sums = z[keys].sum()
        means = z[COSTS].mean()
        sums["accuracy"] = sums.right/sums.n
        sums["group"] = side
        rows.append(sums.join(means).reset_index())
    return pd.concat(rows,ignore_index=True)


def paired(frame):
    # Keep zeros here. They remain visible even if G would emit no alert.
    cols = KEY+["t","d","issued","flag"]
    fields = ["truth","right","early","pre_move","flat","missing","priced","funded","positive",
              "stress_positive","net_bp","stress_bp","gap_path"]
    def at(lag):
        return frame.loc[frame.lag==lag,cols+fields].rename(columns={x:x+"_"+str(lag) for x in fields})
    g = at(180).merge(at(360),on=cols,validate="1:1")
    check(len(g)*len(LAGS)==len(frame),"both receipts")
    a,b = g.truth_180,g.truth_360
    g = g.assign(month=pd.to_datetime(g.t,unit="ms",utc=True).dt.strftime("%Y-%m"),
                 n=1,longs=g.d==1,shorts=g.d==-1,zero=g.d==0,
                 both_right=g.right_180&g.right_360,both_early=g.early_180&g.early_360,
                 fast_only=g.right_180&~g.right_360,slow_only=g.right_360&~g.right_180,
                 conflict=a*b==-1,unresolved=a*b==0,same=a*b==1)
    for s in ("180","360"):
        g["long_ok_"+s] = (g.d==1)&g["right_"+s]
        g["short_ok_"+s] = (g.d==-1)&g["right_"+s]
    return g


def monthly(pairs):
    fields = [c for c in pairs if c not in KEY+["t","d","issued","truth_180","truth_360","month"]]
    results = []
    for name in SPLIT:
        g = pairs[(pairs.window==name)&pairs.issued]
        full = pd.MultiIndex.from_product([[name],sorted(pairs.clock.unique()),METHODS,calendar(name)],
                                          names=KEY+["month"])
        results.append(g.groupby(KEY+["month"])[fields].sum().reindex(full,fill_value=0).reset_index())
    ans = pd.concat(results,ignore_index=True)
    old = pd.read_csv(OLD/"results/monthly.csv")
    orig = ans[ans.method=="O"].merge(old,left_on=["clock","month"],right_on=["method","month"],
                                     suffixes=("","_old"),validate="1:1")
    check(len(orig)==96,"old window map")
    for k in fields:
        if k+"_old" in orig:
            check(np.allclose(orig[k],orig[k+"_old"],rtol=1e-11,atol=1e-9),k)
    return ans


def max_subset(both,fast,slow,r):
    """Best smaller accuracy numerator after retaining exactly r, using impossible hindsight."""
    return min(r, both+fast, both+slow, (r+both)//2)


def ceilings(pairs):
    rows = []
    for key,g in pairs[pairs.issued].groupby(KEY):
        b = int(g.both_right.sum())
        a,c = int(g.fast_only.sum()),int(g.slow_only.sum())
        n = len(g)
        minimum = 20*len(calendar(key[0]))
        reach = [k for k in range(1,n+1) if 10*max_subset(b,a,c,k)>=7*k]
        possible = range(minimum,n+1)
        best = max(possible,key=lambda k:max_subset(b,a,c,k)/k,default=None)
        row = dict(zip(KEY,key))
        row.update(n=n,min_required=minimum,both_right=b,fast_only=a,slow_only=c,
                   neither=n-b-a-c,conflicts=g.conflict.sum(),unresolved=g.unresolved.sum(),
                   max_size_at_70=max(reach,default=0),best_size=best,
                   upper_at_min=max_subset(b,a,c,minimum)/minimum if n>=minimum else None,
                   upper_any=max_subset(b,a,c,best)/best if best else None,
                   marginal_bound=min(1,(b+min(a,c))/minimum) if n>=minimum else None)
        rows.append(row)
    return pd.DataFrame(rows)


def changes(frame):
    rows = []
    for (name,clock),g in frame.groupby(["window","clock"]):
        tables = {k:f.set_index("t").sort_index() for k,f in g.groupby(["method","lag"])}
        def compare(m,i,ref,j):
            a,b = tables[(m,i)],tables[(ref,j)]
            check(a.index.equals(b.index) and b.issued.all(),"pairs")
            for side,u in split(a[a.issued]):
                if not len(u):
                    continue
                v = b.loc[u.index]
                moved = u.d!=v.d
                win = u.right&~v.right
                lose = ~u.right&v.right
                rows.append(dict(window=name,clock=clock,method=m,lag=i,reference=ref,ref_lag=j,
                    group=side,n=len(u),skipped=len(a)-int(a.issued.sum()),changed=moved.sum(),
                    model_right=u.right.sum(),ref_right=v.right.sum(),gain=win.sum(),loss=lose.sum(),
                    neither=(~u.right&~v.right).sum(),both=(u.right&v.right).sum(),
                    changed_neither=(moved&~u.right&~v.right).sum(),
                    sign_shift=(u.truth!=v.truth).sum(),net_right=(win.sum()-lose.sum()),
                    net_early=u.early.sum()-v.early.sum(),rate_delta=u.right.mean()-v.right.mean()))
        for lag in MAIN:
            for method in METHODS:
                if method!="O":
                    compare(method,lag,"O",lag)
            for ref in METHODS:
                if ref not in ("X","O","G"):
                    compare("X",lag,ref,lag)
            for ref in ["O","E"]:
                compare("X",lag+30,ref,lag)
            compare("X",lag+30,"X",lag)
    return pd.DataFrame(rows)


def intervals(month):
    g = month[(month.window=="primary")&(month.clock=="K")]
    months = list(calendar("primary"))
    rng = np.random.Generator(np.random.PCG64(28122620))
    chosen = rng.integers(len(months),size=(20000,len(months)))
    weights = np.column_stack([(chosen==j).sum(1) for j in range(len(months))])
    def pivot(field):
        return g.pivot(index="month",columns="method",values=field).loc[months]
    n = pivot("n")
    check((n.drop(columns="G").to_numpy()==n[["O"]].to_numpy()).all(),"equal denominators")
    size = weights@n.O.to_numpy()
    check((size>0).all() and n.O.sum()==420,"resample size")
    rows = []
    q = .05/18
    for field in ["right_180","right_360","both_early"]:
        counts = pivot(field)
        observed = counts.sum()
        draws = pd.DataFrame(weights@counts.to_numpy(),columns=counts.columns)
        for name in (["O"] if field=="both_early" else ["O","A","J","best_simple"]):
            alt = name=="best_simple"
            value = observed[SIMPLE].max() if alt else observed[name]
            opp = draws[SIMPLE].max(axis=1) if alt else draws[name]
            low,high = np.quantile((draws.X-opp)/size,[q,1-q])
            rows.append(dict(metric=field,reference=name,ref_names=(
                "|".join(k for k in SIMPLE if observed[k]==value) if alt else name),
                n=int(n.O.sum()),X=int(observed.X),ref=int(value),difference=(observed.X-value)/n.O.sum(),
                lower=low,upper=high))
    return pd.DataFrame(rows)


def decision(summary,delta,ci):
    z = summary[(summary.window=="primary")&(summary.clock=="K")&(summary.method=="X")&
                (summary["mode"]=="first")&summary.lag.isin(MAIN)]
    c = delta[(delta.window=="primary")&(delta.clock=="K")&(delta.method=="X")&
              (delta.reference=="O")&(delta.group=="all")&(delta.lag!=delta.ref_lag)]
    check(len(z)==6 and len(c)==2 and len(ci)==9,"gate dimensions")
    test = dict(frequency=bool((z.n>=np.where(z.group=="all",360,90)).all()),
                direction=bool((10*z.right>=7*z.n).all()),
                paired=bool((ci.lower>0).all()),equal_wait=bool((c.net_right>0).all()))
    return dict(checks=test,passes_all=all(test.values()),simulation_only=True)


def run(folder):
    first,aggr = score()
    pairs = paired(first)
    month = monthly(pairs)
    delta = changes(first)
    summary = pd.concat([summarize(first),summarize(aggr)],ignore_index=True)
    ci = intervals(month)
    folder.mkdir(parents=True,exist_ok=False)
    # Only one copy of reference prints is necessary. They are pinned in RG19.
    keep = KEY+["t","lag","d","issued","right","early","pre_move","truth","priced",
               "funded","positive","stress_positive","net_bp","stress_bp"]
    save(first[keep],folder/"ledger.csv.gz")
    for name,df in [("summary",summary),("monthly",month),("corrections",delta),
                    ("intervals",ci),("ceilings",ceilings(pairs))]:
        save(df,folder/(name+".csv"))
    result = decision(summary,delta,ci)
    dump(result,folder/"decision.json")
    print(ci.to_string(index=False))
    print(result)


if __name__=="__main__":
    run(Path(sys.argv[1]))
