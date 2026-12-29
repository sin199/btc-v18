"""Offline mark-to-market, actual funding times and distinct first-path statistics."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from .base import HERE,OLD,SPANS,MAIN,check,verify,save,dump
from .paths import load_paths

SIMPLE=("old","fade15","trend15","fade60","repair","long","short")
ARMS=("X","B","D","allX","allB","B_on_X","D_on_X","X_on_B",*SIMPLE,"XR","BR","DR","XR_on_X")
COUNT="right first opposite untied no_hit tie pre_move eligible lead joint joint_lead first_lost recovered flat silent flag".split()
CASH="gross funding net stress".split()


def policies(primary=None,restored=None):
    """A zero direction is retained for same-roster controls and cannot earn a hit."""
    if primary is None:
        primary=pd.read_csv(HERE/"locked/calls.csv")
        restored=pd.read_csv(HERE/"restored/calls.csv")
    check(primary.t.equals(restored.t),"same roster")
    masks={}
    for k in ("X","B","D"):
        for key,rows in ((k,primary),(k+"R",restored)):
            d=rows[k+"_sent"].to_numpy()
            masks[key]=(d!=0,d)
    mx,mb=masks["X"][0],masks["B"][0]
    for k in ("X","B"):
        d=primary[k+"_raw"].to_numpy()
        masks["all"+k]=(d!=0,d)
    masks.update(B_on_X=(mx,primary.B_raw),D_on_X=(mx,primary.D_raw),X_on_B=(mb,primary.X_raw),
                 XR_on_X=(mx,restored.X_raw))
    for k in SIMPLE:
        d=np.full(len(primary),1 if k=="long" else -1) if k in ("long","short") else primary[k]
        masks[k]=(mx,d)
    out={}
    for name in ARMS:
        keep,side=masks[name]
        out[name]=primary.loc[keep,["t","window"]].assign(d=np.asarray(side)[keep],method=name)
    return out


def costs(x,y,a,b,d,fees):
    """Prices are cents per BTC. Funding rates and index marks are in native units."""
    valid=(x>0)&(y>0)&(d!=0)
    stamps=fees.event_ms.to_numpy()
    check(np.all(np.diff(stamps)>0) and np.all(b[valid]>a[valid]),"fee or holding sequence")
    loc=stamps.searchsorted(a,side="right")
    stop=stamps.searchsorted(b,side="right")
    check(np.all((stop[valid]-loc[valid])<=1),"multiple settlements")
    charged=valid&(stop>loc)
    cash=np.zeros(len(a))
    cash[charged]=(fees.mark.to_numpy()*fees.rate.to_numpy()*100)[loc[charged]]
    base=np.where(valid,x,np.nan)
    gross=d*(y-x)*10000/base
    funding=d*cash*10000/base
    turns=(x+y)/base
    return dict(priced=valid,charged=charged,gross=gross,funding=funding,
                net=gross-funding-7*turns,stress=gross-funding-15*turns)


def score(v,fees):
    d=v.d.to_numpy()
    x,y,a,b=[v[k].to_numpy() for k in ("entry","end","entry_ms","end_ms")]
    check(np.all((x>0)&(y>0)),"expected complete first price paths")
    end=np.sign(y-x)
    first=v.first_side.to_numpy()
    hit=v.hit_sec.to_numpy()
    early=(v.pre_sec.to_numpy()<0)&(hit>=300)&(hit<1800)&(first!=0)
    right=(end*d==1)
    first_ok=(first*d==1)
    opposite=(first*d==-1)
    cols=dict(right=right,first=first_ok,opposite=opposite,untied=(first!=0),
              no_hit=(hit<0),tie=(hit>=0)&(first==0),pre_move=(v.pre_sec.to_numpy()>=0),
              eligible=early,lead=early&first_ok,joint=right&first_ok,joint_lead=right&first_ok&early,
              first_lost=first_ok&~right,recovered=opposite&right,flat=end==0,silent=d==0)
    metrics=costs(x,y,a,b,d,fees)
    def crossing(name,suffix):
        buy=(d==1) if name=="entry" else (d==-1)
        return np.where(buy,v[name+"_buy"+suffix],v[name+"_sell"+suffix])
    alt=costs(crossing("entry",""),crossing("end",""),crossing("entry","_ms"),crossing("end","_ms"),d,fees)
    frame=v["window method t lag d flag entry end entry_ms end_ms hit_sec first_side pre_sec".split()].copy()
    extras={**cols,**metrics,**{"active_"+n:j for n,j in alt.items()}}
    for k,z in extras.items():
        frame[k]=z.astype(np.int8) if z.dtype==bool else z
    frame["up"]=(d>0).astype(int)
    frame["down"]=(d<0).astype(int)
    frame["coin_end"]=(end!=0)*.5
    frame["coin_first"]=(first!=0)*.5
    return frame


def summarize(z,keys):
    columns=["up","down",*COUNT,"priced","charged","active_priced","active_charged","coin_end","coin_first"]
    means=[*CASH,*["active_"+k for k in CASH]]
    groups=z.groupby(keys,sort=True)
    r=groups[columns].sum().join(groups[means].mean()).join(groups.size().rename("n"))
    for k in ["right","first","lead","joint","joint_lead"]:
        r[k+"_rate"]=r[k]/r.n
    r["conditional_first"]=r["first"]/r.untied.replace(0,np.nan)
    r["active_misses"]=r.n-r.active_priced-r.silent
    r["missing"]=r.n-r.priced-r.silent
    return r.reset_index()


def by_side(rows):
    keys=["window","method","lag"]
    out=[]
    for name,mask in (("all",rows.t>0),("long",rows.d>0),("short",rows.d<0),("clean",rows.flag==0)):
        out.append(summarize(rows[mask],keys).assign(group=name))
    return pd.concat(out,ignore_index=True)


def months(name):
    lo,hi=SPANS[name]
    return pd.date_range(pd.Timestamp(lo,unit="ms"),pd.Timestamp(hi,unit="ms"),freq="MS",
                         inclusive="left").strftime("%Y-%m").tolist()


def monthly(rows):
    keys=["window","method","lag","month"]
    table=summarize(rows.assign(month=pd.to_datetime(rows.t,unit="ms",utc=True).dt.strftime("%Y-%m")),keys)
    full=[(w,a,lag,m) for w in SPANS for a in ARMS for lag in MAIN for m in months(w)]
    table=table.set_index(keys).reindex(pd.MultiIndex.from_tuples(full,names=keys)).reset_index()
    for n in ["n","up","down",*COUNT,"priced","charged","missing","active_priced","active_charged","active_misses"]:
        table[n]=table[n].fillna(0).astype(int)
    return table


def both(rows):
    base=["window","method","t"]
    short=rows[rows.lag==180].set_index(base)
    slow=rows[rows.lag==360].set_index(base)
    check(short.index.is_unique and short.d.equals(slow.d),"unchanged alerts across delays")
    r=short[["up","down","silent"]].copy()
    for metric in ["right","first","lead","joint","joint_lead","eligible"]:
        r["both_"+metric]=short[metric]*slow[metric]
    r["eligible_same"]=r.both_eligible*(short.first_side==slow.first_side)
    r["changed_first"]=(short.first_side*slow.first_side==-1).astype(int)
    r["first_went_wrong"]=short["first"]*slow.opposite
    r["first_was_wrong"]=short.opposite*slow["first"]
    z=r.groupby(["window","method"])
    return z.sum().join(z.size().rename("n")).reset_index()


def decomposition(rows):
    """Separate replacements on common dates from gains/losses on entries unique to one policy."""
    result=[]
    for (window,lag),z in rows.groupby(["window","lag"]):
        samples={name:arm.set_index("t") for name,arm in z.groupby("method")}
        for name in ("B","B_on_X","D_on_X","old","fade15","XR","XR_on_X","D","allX","X_on_B"):
            x=samples["X"]
            b=samples[name]
            ix=x.index.intersection(b.index)
            left=x.index.difference(b.index)
            right=b.index.difference(x.index)
            changed=x.loc[ix,"d"]!=b.loc[ix,"d"]
            for k in ["right","first","lead","joint"]:
                delta=x.loc[ix,k]-b.loc[ix,k]
                gain,loss=int((delta>0).sum()),int((delta<0).sum())
                extra=int(x.loc[left,k].sum())
                removed=int(b.loc[right,k].sum())
                total=int(x[k].sum()-b[k].sum())
                check(gain-loss+extra-removed==total,"paired differences")
                result.append(dict(window=window,lag=lag,reference=name,metric=k,common=len(ix),
                                   changed=changed.sum(),gain=gain,loss=loss,common_net=gain-loss,
                                   only_x=len(left),only_ref=len(right),only_x_ok=extra,only_ref_ok=removed,
                                   net_count=total,x_n=len(x),ref_n=len(b),delta_rate=x[k].mean()-b[k].mean()))
    return pd.DataFrame(result)


def criteria(summary,monthly_frame):
    s=summary.query("window=='primary' and method=='X' and lag in [180,360]")
    p=monthly_frame.query("window=='primary' and method=='X' and lag==180")
    sizes={k:int(v) for k,v in p[["n","up","down"]].sum().items()}
    result=dict(sizes=sizes,months=len(p),freq=sizes["n"]/len(p),minimum=int(p.n.min()),
                maximum=int(p.n.max()),at_twenty=int((p.n>=20).sum()),size_ok=sizes["n"]>=600,
                sides_ok=min(sizes["up"],sizes["down"])>=100)
    ends=s[s.group.isin(["long","short"])]
    first=s[s.group=="all"]
    result["end_ok"]=bool(len(ends)==4 and (10*ends.right>=7*ends.n).all())
    result["first_ok"]=bool(len(first)==2 and (10*first["first"]>=7*first.n).all())
    result["all_counts_met"]=all(result[n] for n in ("size_ok","sides_ok","end_ok","first_ok"))
    return result


def run(dest):
    verify("LOCK","DIRECT","MINUTES","PREDICT_CHECK")
    q=load_paths().drop(columns="window")
    active=pd.concat(list(policies().values()),ignore_index=True)
    check(not active.duplicated(["method","t"]).any(),"duplicate predictions")
    z=active.merge(q,on="t",how="left")
    check(len(z)==5*len(active) and len(z[z.lag.isin(MAIN)])==2*len(active),"delivery marks")
    fees=pd.read_csv(OLD/"settlements.csv")
    rows=score(z,fees)
    summary=by_side(rows)
    main=rows[rows.lag.isin(MAIN)].copy()
    bymonth=monthly(main)
    paired=both(main)
    delta=decomposition(main)
    facts=criteria(summary,bymonth)
    dest.mkdir()
    for f,tab in [("ledger.csv.gz",rows),("summary.csv",summary),("monthly.csv",bymonth),
                  ("common.csv",paired),("delta.csv",delta)]:
        save(tab,dest/f)
    dump(facts,dest/"targets.json")
    print("scoring",len(rows),len(summary),len(bymonth),len(paired),len(delta))


if __name__=="__main__":
    run(Path(sys.argv[1]))
