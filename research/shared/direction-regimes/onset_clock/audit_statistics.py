"""Independent monthly inference and full summary replay. Works with published ledgers alone."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

SIMPLE = ("long","short","last","fade1","move15","fade15","flow5","counter5")
FLAGS = ("right flat missing abstain priced funded event_tied time_changed positive stress_positive "
         "flag pre_move early tie no_touch fast first_correct first_opposite").split()
PNL = ["net_bp","stress_bp","gross_bp","funding_bp","boundary_net_bp"]


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def equal(actual,expected,name):
    if pd.isna(actual) and pd.isna(expected):
        return
    if isinstance(expected,(str,bool)):
        check(actual==expected,(name,actual,expected))
    elif not np.isclose(actual,expected,rtol=1e-10,atol=1e-10):
        raise ValueError((name,actual,expected))


def compare_report(summary,ledgers):
    for mode,data in ledgers.items():
        base = summary[summary["mode"]==mode]
        keys = ["window","method","lag","used"]
        index = base.set_index([*keys,"group"])
        grouped = data.groupby(keys)
        check(len(base)==3*len(grouped) and index.index.is_unique,mode)
        for k,sample in grouped:
            for name,side in [("all",0),("long",1),("short",-1)]:
                table = index.loc[(*k,name),:]
                g = sample if side==0 else sample[sample.direction==side]
                n = len(g)
                equal(table.n,n,"count")
                equal(table.eligible,(g.direction!=0).sum(),"eligible")
                sums = g[[f for f in FLAGS if f in g]].sum()
                for field,v in sums.items():
                    equal(table[field],v,field)
                for field in PNL:
                    vals = g.loc[g.priced,field].to_numpy()
                    equal(table[field],np.sum(vals)/len(vals) if len(vals) else np.nan,field)
                mx = np.where(g.flag==1,1,g.right)
                mn = np.where(g.flag==1,0,g.right)
                equal(table.positive_share,g.positive.sum()/g.priced.sum() if g.priced.any() else np.nan,
                      "net-positive fraction")
                equal(table.accuracy,g.right.sum()/n if n else np.nan,"accuracy")
                equal(table.lower_flagged,mn.sum()/n if n else np.nan,"lower")
                equal(table.upper_flagged,mx.sum()/n if n else np.nan,"upper")


def couple(ledger):
    keys = ["window","method","used","t","direction","month","flag","volume_at_t","wait_s"]
    early = ledger[ledger.lag==180].set_index(keys).sort_index()
    later = ledger[ledger.lag==360].set_index(keys).sort_index()
    check(early.index.is_unique and early.index.equals(later.index),"arrival keys")
    x,y = early.return_side,later.return_side
    result = early.index.to_frame(index=False)
    for name in ["right","early","priced","positive","funded","net_bp","stress_bp"]:
        for lag,table in [(180,early),(360,later)]:
            result[name+"_"+str(lag)] = table[name].to_numpy()
    result["both_right"] = (early.right & later.right).to_numpy()
    result["both_early"] = (early.early & later.early).to_numpy()
    result["both_pre_move"] = (early.pre_sec.ge(0) & later.pre_sec.ge(0)).to_numpy()
    result["both_priced"] = (early.priced&later.priced).to_numpy()
    result["correctable"] = (x==y).to_numpy() & (result.direction==-x.to_numpy()) & (result.direction!=0)
    result["conflict"] = ((x!=y)&(x!=0)&(y!=0)).to_numpy()
    result["flat_or_missing"] = ((x==0)|(y==0)).to_numpy()
    result["same_return_sign"] = ((x==y)&(x!=0)).to_numpy()
    result["max_right_sum"] = (x.ne(0)*1+y.ne(0)*1).to_numpy()-result.conflict.astype(int)
    result["lost"] = (early.right & ~later.right).to_numpy()
    result["gained"] = (~early.right & later.right).to_numpy()
    return result


def paired(twins,report):
    fields = ("right_180 right_360 both_right both_early both_pre_move both_priced correctable "
              "conflict flat_or_missing same_return_sign max_right_sum gained lost").split()
    rr = report.set_index(["window","method","used","group"])
    ncheck = 0
    for key,g in twins.groupby(["window","method","used"]):
        for label in ["all","long","short"]+(["V_trigger","no_V_trigger"] if key[1:]==("K",1) else []):
            filt = {"all":np.ones(len(g),bool),"long":g.direction==1,"short":g.direction==-1,
                    "V_trigger":g.volume_at_t==1,"no_V_trigger":g.volume_at_t==0}[label]
            frame = g[filt]
            target = rr.loc[(*key,label),:]
            equal(target.n,len(frame),key)
            for col in fields:
                equal(target[col],frame[col].sum(),col)
            for col,count,num in [("both_rate","both_right",1),("early_rate","both_early",1),
                                  ("oracle_both","same_return_sign",1),("oracle_average","max_right_sum",2)]:
                equal(target[col],frame[count].mean()/num,col)
            ncheck += 1
    check(ncheck==len(report) and rr.index.is_unique,"paired rows")


def months(twins,table,freq):
    output = {}
    picks = twins[twins.used==1].copy()
    picks["utc"] = pd.to_datetime(picks.t,unit="ms",utc=True).dt.strftime("%Y-%m")
    check((picks.month==picks.utc).all(),"UTC month")
    months = pd.period_range("2023-12","2026-11",freq="M").astype(str)
    source = table.set_index(["window","method","month"])
    check(len(source)==36*13 and source.index.is_unique and len(freq)==26,"monthly table size")
    for (w,m),g in picks.groupby(["window","method"]):
        observed = []
        for month in (months[:30] if w=="primary" else months[30:]):
            s = g[g.utc==month]
            count = source.loc[(w,m,month),:]
            long,short = s.direction==1,s.direction==-1
            computed = dict(n=len(s),longs=long.sum(),shorts=short.sum(),
                            long_ok_180=(long&s.right_180).sum(),long_ok_360=(long&s.right_360).sum(),
                            short_ok_180=(short&s.right_180).sum(),short_ok_360=(short&s.right_360).sum())
            for col in table.columns:
                if col in ("window","method","month"):
                    continue
                equal(count[col],computed[col] if col in computed else s[col].sum(),col)
            observed.append([len(s),s.right_180.sum(),s.right_360.sum(),s.both_early.sum()])
        v = np.asarray(observed,dtype=np.int64)
        row = freq[(freq.window==w)&(freq.method==m)].iloc[0]
        for key,amount in dict(months=len(v),signals=len(g),per_month=len(g)/len(v),min_month=min(v[:,0]),
                               max_month=max(v[:,0]),median_month=np.median(v[:,0]),zero=sum(v[:,0]==0),
                               at_least_20=sum(v[:,0]>=20),both_70=sum((v[:,0]>0)&
                               (np.minimum(v[:,1],v[:,2])*10>=7*v[:,0]))).items():
            equal(row[key],amount,(w,m,key))
        if w=="primary":
            output[m] = v
    return output


def bounds(samples,q):
    if len(samples)==0:
        return np.nan
    v = np.sort(samples)
    a = q*(len(v)-1)
    lo,hi = int(np.floor(a)),int(np.ceil(a))
    return v[lo]+(a-lo)*(v[hi]-v[lo])


def intervals(data,reported,decision):
    # Draw actual 30-month index vectors. Do not use the production weights or numpy.quantile.
    rg = np.random.default_rng(28122619)
    draws = np.vstack([np.arange(30),rg.integers(30,size=(20_000,30))])
    rates = {}
    for label,array in data.items():
        v = array[draws].sum(axis=1)
        rates[label] = np.full((len(v),3),np.nan)
        np.divide(v[:,1:],v[:,0,None],out=rates[label],where=v[:,0,None]>0)
    rates["best_simple"] = np.maximum.reduce([rates[c] for c in SIMPLE])
    for lag,j in [(180,0),(360,1)]:
        best = [c for c in SIMPLE if rates[c][0,j]==rates["best_simple"][0,j]]
        check(best==decision["best_simple"][str(lag)],"simple winner")
    index = reported.set_index(["metric","other"])
    check(len(index)==7 and index.index.is_unique,"interval count")
    ok = slower = True
    errors = []
    for key in ("C","V","H","U","best_simple"):
        delta = rates["K"]-rates[key]
        for metric,j in ([("right_180",0),("both_early",2)] if key in ["C","V"] else [("right_180",0)]):
            r = index.loc[(metric,key),:]
            vals = delta[1:,j]
            finite = vals[np.isfinite(vals)]
            q = 1/280
            lower,upper = bounds(finite,q),bounds(finite,1-q)
            positive = len(finite)==20000 and lower>0
            ok &= bool(positive)
            for field,val in dict(delta=delta[0,j],draws=20000,undefined=20000-len(finite),
                                  low=lower,high=upper,positive=bool(positive)).items():
                equal(r[field],val,(field,metric,key))
            errors.extend([abs(lower-r.low),abs(upper-r.high)])
            if j==0:
                equal(r.delta_360,delta[0,1],("slow",key))
                slower &= bool(delta[0,1]>0)
    return ok,slower,float(np.nanmax(errors))


def validate(results,dest):
    raw = pd.read_csv(results/"ledger.csv.gz")
    sides = pd.read_csv(results/"aggressive.csv.gz")
    overall = pd.read_csv(results/"summary.csv")
    compare_report(overall,{"first":raw,"aggressive":sides})
    twins = couple(raw)
    paired(twins,pd.read_csv(results/"paired.csv"))
    table = pd.read_csv(results/"monthly.csv")
    calendar = months(twins,table,pd.read_csv(results/"frequency.csv"))
    decision = json.loads((results/"decision.json").read_text())
    ci,slower,e = intervals(calendar,pd.read_csv(results/"contrasts.csv"),decision)
    subset = twins[(twins.method=="K")&(twins.window=="primary")&(twins.used==1)]
    n = dict(n=len(subset),longs=int((subset.direction>0).sum()),shorts=int((subset.direction<0).sum()))
    accuracy = {}
    for key,sign in [("n",0),("longs",1),("shorts",-1)]:
        part = subset if not sign else subset[subset.direction==sign]
        for d in ("180","360"):
            accuracy[key+"_"+d] = bool(len(part) and part["right_"+d].sum()*10>=7*len(part))
    gates = dict(sample=n["n"]>=600 and n["longs"]>=100 and n["shorts"]>=100,
                 accuracy=all(accuracy.values()),intervals=ci,slower=slower)
    check(decision["accuracy"]==accuracy and decision["sample"]==n and decision["gates"]==gates and
          decision["passed"]==all(gates.values()),"gate check")
    report = dict(summary_rows=len(overall),paired_alerts=len(twins),monthly_rows=len(table),intervals=7,
                  resamples=20_000,max_interval_error=e,passed=all(gates.values()),gates=gates)
    with dest.open("x") as f:
        json.dump(report,f,indent=2,sort_keys=True)
        f.write("\n")
    print(report)


if __name__=="__main__":
    validate(*map(Path,sys.argv[1:]))
