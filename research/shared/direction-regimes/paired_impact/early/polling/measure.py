"""Account for missed messages separately from direction errors on those received."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from ...delivery import C,COST,measure
from ...independent import verify_files
from ...base import check,save
from ..waves import alerts,episodes
from .inbox import HERE

KEY = ["window","method","scenario","phase"]
GROUP = KEY+["policy"]
EVENTS = ["priced","funded","event_tied","time_changed","positive","stress_positive","first",
          "first_wrong","tie","no_touch","no_entry","first_fast","pre_move","right","flat",
          "missing","lead","early"]
POLICIES = ["batch","latest","clean"]


def ledger():
    verify_files(HERE,"LOCK")
    verify_files(HERE,"PRICES")
    sched = pd.read_csv(HERE/"routes.csv.gz")
    rates = pd.read_csv(HERE/"prices.csv.gz")
    q = sched.merge(rates,on=["t","lag"],validate="m:1")
    all_calls = alerts()
    x = all_calls[all_calls.method.isin(list("SOF"))]
    joined = x.merge(q,on="t").sort_values(KEY+["t"],ignore_index=True)
    check(len(joined)==len(x)*11 and not joined.duplicated(KEY+["t"]).any(),"received once per phase")
    vals = measure(joined[C].to_numpy()[:,None,:],joined.d.to_numpy())
    for name,v in vals.items():
        joined[name] = v[:,0]
    joined["lead"] = joined["first"]&~joined.pre_move&joined.hit_sec.between(300,1799)
    joined["received"] = joined.t+joined.lag*1000
    joined["month"] = pd.to_datetime(joined.t,unit="ms",utc=True).dt.strftime("%Y-%m")
    check((joined.poll+30000==joined.received).all(),"receipt")
    check(joined.groupby(KEY).received.diff().dropna().ge(3600000).all(),"no duplicated events")
    return joined


def groups(frame):
    tables = []
    for label,d in (("all",0),("long",1),("short",-1)):
        a = frame if not d else frame[frame.d==d]
        tables.append(a.assign(group=label))
    return pd.concat(tables,ignore_index=True)


def by_policy(data):
    for name in POLICIES:
        q = data if name=="batch" else data[data.scenario!="instant"]
        # Suppressed rows stay in the denominator, but incur no returns and no fictitious wins.
        r = q[KEY+["month","d"]].copy()
        r["policy"],r["source"],r["sent"] = name,1,q[name].astype(int)
        r["suppressed"] = ~q[name]
        for key in ["right","pre_move","lead","early"]:
            r["suppressed_"+key] = ~q[name]&q[key]
        for key in EVENTS:
            r[key] = q[name]&q[key]
        for key in COST:
            r[key] = q[key].where(q[name])
        yield r


def totals(data):
    x = pd.concat(list(by_policy(data)),ignore_index=True)
    counts = ["source","sent","suppressed","suppressed_right","suppressed_pre_move",
              "suppressed_lead","suppressed_early"]+EVENTS
    def aggregate(tab,cols):
        grouped = tab.groupby(cols)
        out = grouped[counts].sum().join(grouped[COST].mean()).reset_index()
        check(out.source.eq(out.sent+out.suppressed).all(),"source accounting")
        check(out.sent.eq(out["first"]+out.first_wrong+out.tie+out.no_touch+out.no_entry).all(),"onset")
        out["per_original"] = out.right/out.source
        out["per_received"] = out.right/out.sent.replace(0,np.nan)
        out["first_per_sent"] = out["first"]/out.sent.replace(0,np.nan)
        out["lead_per_sent"] = out.lead/out.sent.replace(0,np.nan)
        return out
    side = aggregate(groups(x),GROUP+["group"])
    side["monthly"] = side.sent/np.where(side.window=="primary",30,6)
    month = aggregate(x,GROUP+["month"])
    check(len(month)==3*31*36,"every calendar month including delivery zeros")
    keys = GROUP
    z = groups(x).groupby(keys+["group"]).sent.sum().unstack()
    check((z["all"]==z.long+z.short).all(),"directions")
    return side,month


def changes(data):
    index = ["window","method","phase","t"]
    ready,late = [data[data.scenario==k].set_index(index).sort_index() for k in ("ready","late")]
    check(ready.index.equals(late.index),"calendar pairs")
    changed = ready.lag!=late.lag
    check(((late.lag-ready.lag)==300*changed).all(),"one cycle or unchanged")
    tables = []
    for policy in POLICIES:
        q = pd.DataFrame(index=ready.index).assign(source=1,extra_wait=changed)
        a,b = ready[policy],late[policy]
        q["both_sent"],q["lost"],q["added"],q["neither"] = a&b,a&~b,b&~a,~a&~b
        for metric in ("right","first","lead","early"):
            was = a&ready[metric]
            is_now = b&late[metric]
            q[metric+"_retained"] = was&is_now
            q[metric+"_lost"] = was&~is_now
            q[metric+"_added"] = ~was&is_now
            q[metric+"_lost_both_sent"] = a&b&was&~is_now
            q[metric+"_added_both_sent"] = a&b&~was&is_now
        tables.append(q.groupby(level=index[:-1]).sum().reset_index().assign(policy=policy))
    return pd.concat(tables,ignore_index=True)


def coverage(data):
    episodes_by_w = {k:g for k,g in episodes().groupby("window")}
    rows = []
    for key,a in data.groupby(KEY):
        e = episodes_by_w[key[0]]
        truth = e.side.to_numpy()
        for policy in POLICIES if key[2]!="instant" else ["batch"]:
            issued = a[a[policy]]
            received = issued.received.to_numpy()
            for edge in (0,59):
                time = e.touch.to_numpy()+1000*edge
                lo,hi = received.searchsorted(time-1800000),received.searchsorted(time-300000,side="right")
                check(((hi-lo)<=1).all(),"overlapping messages")
                found = hi!=lo
                check(len(np.unique(lo[found]))==found.sum(),"repeated message")
                sign = np.zeros(len(truth),int)
                sign[found] = issued.d.to_numpy()[lo[found]]
                for kind,mask in (("all",truth!=0),("up",truth==1),("down",truth==-1)):
                    yes = ((sign==truth)&mask).sum()
                    rows.append(dict(**dict(zip(KEY,key)),policy=policy,edge=edge,group=kind,
                        total=mask.sum(),aligned=yes,opposite=((sign==-truth)&mask).sum(),
                        absent=((sign==0)&mask).sum(),missed=mask.sum()-yes,recall=yes/mask.sum()))
    return pd.DataFrame(rows)


def run(out):
    x = ledger()
    g,m = totals(x)
    diff = changes(x)
    w = coverage(x)
    out.mkdir(parents=True,exist_ok=False)
    for name,tab in [("ledger.csv.gz",x),("summary.csv",g),("months.csv",m),("boundaries.csv",diff),
                     ("waves.csv",w)]:
        save(tab,out/name)
    keep = g[(g.phase<=0)&(g.method=="S")&(g.group=="all")]
    print(keep[["window","scenario","policy","source","sent","right","first","lead","early","net_bp"]].to_string(index=False))


if __name__=="__main__":
    run(Path(sys.argv[1]))
