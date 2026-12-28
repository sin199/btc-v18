"""Attribute changes in dispatch to specific historical scores without refitting or reading outcomes."""
from datetime import datetime, timezone
import json
from math import exp, fsum
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .audit_lock import rebuild
from .source import ROOT, START, DAY, M, check, load, save


def independent_score(fit,row):
    z = [1.]+[max(-4.,min(4.,(float(x)-m)/d)) for x,m,d in
              zip(row,fit["mean"],fit["sd"],strict=True)]
    def logistic(y):
        return 1/(1+exp(-fsum(a*b for a,b in zip(z,fit[y],strict=True))))
    return round(100_000_000*(logistic("up")-logistic("down")))


def stamp(t):
    return datetime.fromtimestamp(t/1000,tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def run(folder,dest):
    p,s = load(folder,"perp.npy"),load(folder,"spot.npy")
    raw = pd.read_csv(ROOT/"exposure/changed.csv")
    rebuilt = raw[raw.raw_trades>0]
    counter = p.copy()
    columns = ["raw_"+c for c in ("open","high","low","close","quantity","buy","trades")]
    counter[(rebuilt["at"].to_numpy()-START)//M] = rebuilt[columns].to_numpy()
    weights = json.loads((ROOT/"locked/models.json").read_text())["fits"]
    fit = {r["block"]:r["full"] for r in weights}
    states = pd.read_csv(ROOT/"locked/states.csv.gz")
    trace = pd.read_csv(ROOT/"ranking/trace.csv")
    sent_delta = trace[trace.one_dispatch].sort_values(["clock","t"])
    changes = pd.read_csv(ROOT/"exposure/clock_deltas.csv")
    check(changes.change.eq("added").all(),"only additions observed")
    # No changed minute before the old clock state log or in an omitted tail near a window boundary.
    check(rebuilt["at"].min()>=int(states.t.min()) and
          rebuilt["at"].max()+62*M<int(states.loc[states.window.eq("primary"),"t"].max()),"coverage")
    output = []
    for event in sent_delta.itertuples():
        k,t = event.clock,event.t
        before = states[states.clock==k].t.to_numpy()
        extra = changes[changes.clock==k].t.to_numpy()
        after = np.union1d(before,extra)
        def levels(times,src,tag):
            eligible = times[(times>=t-120*DAY)&(times<=t)]
            if t not in eligible:
                check(pd.isna(getattr(event,"score_"+tag)),"missing current")
                return None
            x = rebuild(src,s,(eligible-START)//M)
            q = {a:independent_score(fit[event.block],v) for a,v in zip(eligible,x,strict=True)}
            current = q.pop(t)
            check(current==getattr(event,"score_"+tag) and current!=0,"current score")
            same = {a:u for a,u in q.items() if u*current>0}
            strong = {a:u for a,u in same.items() if abs(u)>=abs(current)}
            check(len(same)==getattr(event,"prior_"+tag) and
                  len(strong)==getattr(event,"ge_"+tag),"historical count")
            return strong
        old = levels(before,p,"old")
        new = levels(after,counter,"new")
        check(new is not None,"no eligibility losses observed")
        def explain(reason,cause,points):
            diagnostics = {}
            if reason=="new_candidate":
                i = (t-START)//M
                for version,book in (("old",p),("new",counter)):
                    a = book[i-60:i+1]
                    diagnostics.update({version+"_empty_61":int((a[:,4]==0).sum()),
                                        version+"_volume_multiple":30*a[-1,4]/a[-31:-1,4].sum(),
                                        version+"_previous_multiple":30*a[-2,4]/a[-32:-2,4].sum(),
                                        version+"_count_multiple":30*a[-1,6]/a[-31:-1,6].sum()})
                check(diagnostics["old_empty_61"]>0 and diagnostics["new_empty_61"]==0,
                      "source of eligibility")
            output.append(dict(clock=k,t=t,utc=stamp(t),cause=reason,old=event.reason_old,
                               new=event.reason_new,ge_old=event.ge_old,ge_new=event.ge_new,
                               trigger_t=cause,trigger_utc=stamp(cause),delay_minutes=(t-cause)//M,
                               trigger_score=points,**diagnostics))
        if old is None:
            check(event.first_added and t in extra,"newly eligible")
            explain("new_candidate",t,event.score_new)
        elif event.removed:
            check(event.ge_old<48<=event.ge_new and event.score_old==event.score_new,"rank crossing")
            check(old.keys()<=new.keys(),"unexpected offset")
            for a in sorted(new.keys()-old.keys()):
                explain("new_prior" if a in extra else "changed_prior",a,new[a])
        else:
            check(event.reason_old=="cooldown" and event.reason_new=="send","unblocked")
            z = sent_delta[(sent_delta.clock==k)&sent_delta.removed&sent_delta.t.between(t-59*M,t-M)]
            check(len(z)==1,"timer parent")
            explain("released_by_prior_removal",int(z.t.iloc[0]),int(z.score_old.iloc[0]))
    result = pd.DataFrame(output)
    check(len(result.drop_duplicates(["clock","t"]))==len(sent_delta),"attribution coverage")
    save(result,dest)
    print(result.to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
