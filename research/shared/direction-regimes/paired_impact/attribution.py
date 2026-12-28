"""Post-result decomposition only. Never modify, issue, reclassify or train signals."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .base import (M, START, MAIN, SPLIT, OLD, HERE, inputs, save, previous, check)
from .coverage import waves
from .audit_model import verify

BUCKETS = ["outside", "incomplete", "neither", "quiet_only", "shock_only", "disjoint",
           "rank", "cooldown", "send"]


def lookup(p,s,t):
    i = (t-START)//M
    valid = np.ones(len(t),bool)
    for k in range(61):
        valid &= (p[i-k,4]>0)&(s[i-2-k,4]>0)
    low = np.minimum.reduce([p[i-k,2] for k in range(11)])
    high = np.maximum.reduce([p[i-k,1] for k in range(11)])
    quiet = high*500<=low*501
    total = np.sum([p[i-k,6] for k in range(1,31)],axis=0)
    past = total-p[i-1,6]+p[i-31,6]
    shock = (p[i,6]*15>=total)&(p[i-1,6]*15<past)
    return valid,quiet,shock


def classify(w,p,s,candidates,lo,hi,lag,edge):
    # The touch minute is indexed by its start. Include both endpoints of the lead interval.
    touch = w.touch.to_numpy()+edge*1000
    first = ((touch-lag*1000-30*M+M-1)//M)*M
    stamps = first[:,None]+np.arange(26)*M
    legal = ((stamps>=lo)&(stamps+37*M<=hi)&
             (stamps<=touch[:,None]-lag*1000-5*M))
    times,back = np.unique(stamps[legal],return_inverse=True)
    ok,q,a = lookup(p,s,times)
    reason = candidates.reason.reindex(times,fill_value="none").to_numpy()
    check(np.array_equal(reason!="none",ok&q&a),"candidate reconstruction")
    def count(condition):
        grid = np.zeros(legal.shape,bool)
        grid[legal] = condition[back]
        return grid.sum(1)
    valid = count(ok)
    quiet = count(ok&q)
    jump = count(ok&a)
    together = count(ok&q&a)
    cooled = count(reason=="cooldown")
    sent = count(reason=="send")
    check(np.all(sent<=1),"overlap")
    causes = np.select([sent>0,cooled>0,together>0,legal.sum(1)==0,valid==0,
                        (quiet==0)&(jump==0),quiet==0,jump==0],
                       ["send","cooldown","rank","outside","incomplete",
                        "neither","shock_only","quiet_only"],default="disjoint")
    choice = stamps.copy()
    code = np.zeros_like(stamps,bool)
    code[legal] = (reason=="send")[back]
    choice[~code] = -1
    return w.assign(lag=lag,edge=edge,slots=legal.sum(1),complete=valid,quiet=quiet,
                    shock=jump,both=together,denied=cooled,stage=causes,t=choice.max(1))


def run(folder,out):
    verify("RESULTS","LOCK")
    previous("locked/states.csv.gz")
    p,s = inputs(folder)
    w = waves()
    states = pd.read_csv(OLD/"locked/states.csv.gz",usecols=["t","clock","reason"])
    states = states[states.clock=="K"].set_index("t")
    proof = pd.read_csv(HERE/"results/waves.csv")
    proof = proof[(proof.clock=="K")&(proof.method=="O")].set_index(["window","lag","edge","group"])
    data,rows = [],[]
    for name,(lo,hi) in SPLIT.items():
        for lag in MAIN:
            for edge in (0,59):
                info = classify(w[w.window==name],p,s,states,lo,hi,lag,edge)
                data.append(info)
                for tag,df in [("all",info),("up",info[info.side==1]),("down",info[info.side==-1])]:
                    counts = df.stage.value_counts().reindex(BUCKETS,fill_value=0).to_dict()
                    r = proof.loc[(name,lag,edge,tag)]
                    n = sum(counts[k] for k in BUCKETS[:6])
                    check((r.total,r.available,r.cooldown,r["rank"],r.no_candidate)==
                          (len(df),counts["send"],counts["cooldown"],counts["rank"],n),
                          "stage mismatch")
                    rows.append(dict(window=name,lag=lag,edge=edge,group=tag,total=len(df),
                                no_candidate=n,**counts))
    out.mkdir(parents=True,exist_ok=False)
    all_rows = pd.concat(data,ignore_index=True)
    save(all_rows,out/"lead_windows.csv.gz")
    summary = pd.DataFrame(rows)
    save(summary,out/"stages.csv")
    reconcile(all_rows,out)
    print(summary[summary.group=="all"].to_string(index=False))


def reconcile(info,out):
    ledger = pd.read_csv(HERE/"results/ledger.csv.gz")
    book = ledger[(ledger.clock=="K")&ledger.method.isin(["O","X"])&ledger.lag.isin(MAIN)]
    calls = book.pivot(index=["window","t","lag","truth"],columns="method",values="d").reset_index()
    records,combos = [],[]
    for edge in (0,59):
        active = info[(info.t>=0)&(info.edge==edge)]
        df = calls.merge(active[["window","t","lag","anchor","touch","side"]],how="left",
                         on=["window","t","lag"],validate="1:1")
        check(len(active)==df.touch.notna().sum(),"paired coverage")
        df = df.fillna({"anchor":-1,"touch":-1,"side":0}).astype({"anchor":int,"touch":int,"side":int})
        df["edge"] = edge
        combos.append(df)
        for (window,lag),h in df.groupby(["window","lag"]):
            for category,sub in [("matched",h[h.side!=0]),("other",h[h.side==0])]:
                changed = sub.X!=sub.O
                hit = (sub.X==sub.truth)&changed
                drop = (sub.O==sub.truth)&changed
                wave_win = (sub.X==sub.side)&changed
                wave_loss = (sub.O==sub.side)&changed
                records.append(dict(window=window,lag=lag,edge=edge,category=category,n=len(sub),
                    changed=changed.sum(),right_O=(sub.O==sub.truth).sum(),right_X=(sub.X==sub.truth).sum(),
                    rescued=hit.sum(),spoiled=drop.sum(),new_wave=wave_win.sum(),lost_wave=wave_loss.sum(),
                    wave_win_and_right=(wave_win&hit).sum(),wave_win_but_spoiled=(wave_win&drop).sum(),
                    wave_loss_but_right=(wave_loss&hit).sum(),wave_loss_and_spoiled=(wave_loss&drop).sum(),
                    aligned_endpoints=(sub.truth*sub.side==1).sum(),
                    opposed_endpoints=(sub.truth*sub.side==-1).sum(),unresolved=(sub.truth==0).sum()))
    save(pd.concat(combos,ignore_index=True),out/"two_targets.csv.gz")
    save(pd.DataFrame(records),out/"overlap.csv")


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
