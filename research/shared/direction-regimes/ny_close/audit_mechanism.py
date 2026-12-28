"""Check each first trade and independently bootstrap the paired daily contrasts."""
from collections import defaultdict
from pathlib import Path
import sys
import numpy as np

from paired_impact.independent import read,same
from paired_impact.early.audit_market import retrieve
from onset_clock.audit_market import seen
from .audit_comparison import quantile
from .design import ROOT,BEFORE,inputs,verify,check,dump


def audit(source,proofs,tape,cache,results,dest):
    verify("CLOCK_DESIGN","CLOCK_CODE","TAPE","LOCK")
    p,_ = inputs(source)
    data = {int(r["t"]):r for r in read(ROOT/"locked/calls.csv")}
    keys = set(data)
    days = {r["date"]:r for r in read(BEFORE/"selector/integrity/calendar/daily.csv")}
    pieces = retrieve(cache,"hourly",keys,keys,tape,days,proofs)
    pending = defaultdict(dict)
    curve = defaultdict(list)
    tag = {}
    differences = 0
    for r in read(results/"dates.csv.gz"):
        t = int(r["t"])
        old = data.pop(t)
        check(all(old[key]==r[key] for key in ["day","window","clock","W","t"]) and
              r["month"]==r["day"][:7],"time")
        i = (t-1638316800000)//60000
        x = np.vstack([pieces[t+z*60000] for z in range(37)])
        values = []
        for col,k in (("start",360),("top",660),("stop",960)):
            px,stamp,_ = seen(x,k,0)
            same(col,r[col],px)
            same(col,r[col+"_ms"],stamp)
            values.append(int(px))
        same("complete",r["available"],int(all(values)))
        summary = {}
        for j,stem in [(0,"before"),(1,"after")]:
            q = 6+5*j
            ticks = x[60*q:60*(q+5)]
            v = int(ticks[:,5].sum())+int(ticks[:,6].sum())
            n = int(ticks[:,7].sum())
            dv = v-sum(int(p[i+k,4]) for k in range(q,q+5))
            dn = n-sum(int(p[i+k,6]) for k in range(q,q+5))
            differences += int(bool(dv or dn))
            signed = abs_bp = win = None
            if all(values):
                signed = int(r["W"])*10000*(values[j+1]-values[j])/values[j]
                abs_bp,win = abs(signed),float(signed>0)
            stats = dict(btc=v/1000,trades=n,abs_bp=abs_bp,signed_bp=signed,right=win,
                         trade_diff=dn,quantity_diff=dv)
            for name,answer in stats.items():
                same(name,r[stem+"_"+name],answer)
                summary[stem,name] = answer
        idx = r["window"],r["day"]
        pending[idx][r["clock"]] = summary,all(values),i
        tag[idx,r["clock"]] = int(r["paired"])
    check(not data,"missing rows")
    groups = defaultdict(list)
    n = 0
    for (w,date),entry in sorted(pending.items()):
        check(sorted(entry)==["14:50","15:50"],"paired records")
        together = all(v[1] for v in entry.values())
        for clock,(info,valid,k) in entry.items():
            check(tag[(w,date),clock]==int(together),"wrong dates")
            if together:
                for j in range(-10,20):
                    curve[w,clock,j].append(p[k+11+j])
        if together:
            n += 1
            groups[w].append((date,entry["14:50"][0],entry["15:50"][0]))
    for row in read(results/"profile.csv"):
        sample = curve.pop((row["window"],row["clock"],int(row["minute"])))
        active = [v for v in sample if v[4]]
        values = dict(observations=len(sample),traded=len(active),
                      avg_volume_btc=sum(int(v[4]) for v in sample)/(1000*len(sample)),
                      avg_range_bp=sum(10000*(int(v[1])-int(v[2]))/int(v[0]) for v in active)/len(active),
                      avg_trades=sum(int(v[6]) for v in sample)/len(sample))
        for key,truth in values.items():
            same(key,row[key],truth)
    check(not curve,"minute chart")
    effects = {(r["window"],r["metric"],r["comparison"]):r for r in read(results/"effects.csv")}
    for w,sample in groups.items():
        months = sorted({d[:7] for d,_,_ in sample})
        size = len(months)
        draw = np.random.default_rng(21450).integers(size,size=20000*size).reshape(-1,size)
        ii = np.array([months.index(d[:7]) for d,_,_ in sample])
        denom = np.bincount(ii)[draw].sum(axis=1)
        for key in ["abs_bp","signed_bp","right","trades","btc"]:
            x = np.array([[a[part,key] for a in (s,t) for part in ("before","after")]
                          for d,s,t in sample])
            a,b,c,d = x.T
            estimates = dict(pre15=a,post15=b,pre16=c,post16=d,
                             delta15=b-a,delta16=d-c,difference=(d-b)-(c-a))
            for name,v in estimates.items():
                row = effects.pop((w,key,name))
                totals = np.bincount(ii,weights=v)
                boot = totals[draw].sum(axis=1)/denom
                same("n",row["n"],len(sample))
                same("point",row["estimate"],float(v.mean()))
                same("lower",row["low"],quantile(boot,.025))
                same("upper",row["high"],quantile(boot,.975))
    check(not effects,"missing comparisons")
    report = dict(paired_days=n,marks=3*len(keys),windows=2*len(keys),
                  turnover_disagreements=differences,intervals=70,profile_rows=120,errors=0)
    dump(report,dest)
    print(report)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
