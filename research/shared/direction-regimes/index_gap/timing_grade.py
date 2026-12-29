"""Score the fixed old directions on the locked alternative calendars."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import HERE,OLD,MAIN,SPANS,LAGS,verify,save,dump,check
from .timing import ARMS,CONTROLS
from .grade import COUNT,months,score,by_side,both,summarize,criteria
from .paths import load_paths


def ledger():
    slots=pd.read_csv(HERE/"timing-lock.csv")
    emit=[]
    for arm in ARMS:
        d=slots[arm+"_sent"]
        keep=(slots.Z_sent!=0) if arm in CONTROLS else (d!=0)
        emit.append(slots.loc[keep,["window","t"]].assign(method=arm,d=d[keep]))
    offers=pd.concat(emit,ignore_index=True)
    check(not offers.duplicated(["method","t"]).any(),"ambiguous offer")
    quotes=load_paths()
    z=offers.merge(quotes,on=["window","t"],how="left")
    check(len(z)==len(offers)*len(LAGS) and z.entry.notna().all(),"lost price")
    return score(z,pd.read_csv(OLD/"settlements.csv"))


def calendar(rows):
    group=["window","method","lag","month"]
    x=rows.assign(month=pd.to_datetime(rows.t,unit="ms",utc=True).dt.strftime("%Y-%m"))
    table=summarize(x,group).set_index(group)
    grid=[(w,k,l,m) for w in SPANS for k in ARMS for l in MAIN for m in months(w)]
    out=table.reindex(pd.MultiIndex.from_tuples(grid,names=group)).reset_index()
    fields=["n","up","down",*COUNT,"priced","charged","missing","active_priced",
            "active_charged","active_misses"]
    out[fields]=out[fields].fillna(0).astype(int)
    out[["coin_end","coin_first"]]=out[["coin_end","coin_first"]].fillna(0.)
    return out


def disagreements(previous):
    """Compare the two signs only where they differ. Also retain empty categories."""
    out=[]
    for (w,lag),p in previous.groupby(["window","lag"]):
        x=p[p.method=="X"].set_index("t")
        o=p[p.method=="old"].set_index("t")
        check(x.index.equals(o.index) and x.d.abs().eq(1).all() and o.d.abs().eq(1).all(),
              "same-time comparison")
        unlike=x.d.ne(o.d)
        for key,mask in (("all",unlike),("touch",unlike&x.untied.eq(1)),
                         ("none",unlike&x.no_hit.eq(1)),("tie",unlike&x.tie.eq(1))):
            a,b=x.loc[mask],o.loc[mask]
            def counts(z,name):
                return {name+"_"+metric:z[metric].sum()
                        for metric in ("right","first","first_lost","recovered","joint","lead")}
            out.append(dict(window=w,lag=lag,group=key,n=len(a),flat=a.flat.sum(),**counts(a,"X"),
                            **counts(b,"old"),net_right=a.right.sum()-b.right.sum(),
                            net_first=a["first"].sum()-b["first"].sum()))
    return pd.DataFrame(out)


def turnover(rows):
    """Separate changing the calendar from changing the sign. Only the former may differ."""
    out=[]
    for (w,lag),p in rows.groupby(["window","lag"]):
        u=p[p.method=="U"].set_index("t")
        def present(name):
            return u.index.isin(p[p.method==name].t)
        z=present("Z")
        for ref in ("O","F","ZB","ZD"):
            r=present(ref)
            for label,mask in (("both",z&r),("only_Z",z&~r),("only_ref",~z&r),("neither",~z&~r)):
                sub=u[mask]
                counts={key:sub[key].sum() for key in ("right","first","untied","lead","joint","up","down")}
                out.append(dict(window=w,lag=lag,reference=ref,group=label,n=len(sub),**counts))
    return pd.DataFrame(out)


def run(dest):
    verify("TIMING_LOCK","TIMING_DESIGN","LOCK","RESULTS","CHECKS")
    check(not dest.exists(),"new destination required")
    previous=pd.read_csv(HERE/"results/ledger.csv.gz")
    rows=ledger()
    main=rows[rows.lag.isin(MAIN)]
    summary=by_side(rows)
    monthly=calendar(main)
    # Reuse the exact RG22 gates. This remapping affects only the criteria function.
    def as_design(frame):
        return frame[frame.method=="Z"].assign(method="X")
    targets=criteria(as_design(summary),as_design(monthly))
    dest.mkdir()
    for key,frame in [("ledger.csv.gz",rows),("summary.csv",summary),("monthly.csv",monthly),
                      ("common.csv",both(main)),("turnover.csv",turnover(main)),
                      ("disagreement.csv",disagreements(previous[previous.lag.isin(MAIN)]))]:
        save(frame,dest/key)
    dump(targets,dest/"targets.json")
    print("observations",len(rows),"groups",len(summary),"months",len(monthly),targets)


if __name__=="__main__":
    run(Path(sys.argv[1]))
