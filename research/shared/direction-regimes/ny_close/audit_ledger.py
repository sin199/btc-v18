"""Independent integer/cash replay from the registered times, signs and price fields.

This module has no dependency on the score builder. Directional prices are in
cents. The Decimal ledger calculates gain and fee on each side of one BTC.
"""
from collections import Counter,defaultdict
from pathlib import Path
import json
import sys
from paired_impact.independent import Funding, AVERAGES, read, month, same, scored
from paired_impact.contrast.audit_market import mapping
from .design import ROOT, check, dump, verify

ARMS = ["W","P","trend15","fade15","fade50","long","short"]
LAGS = [90,180,210,270,330,360,390]
TARGETS = ["right","first_correct","lead","early","decisive","positive","stress_positive"]
PX = ["entry","end","entry_ms","end_ms"]
NOMINAL = ["pre_sec","refresh_pre_sec","first_side","hit_sec"]


def votes():
    rows = {}
    refresh = {int(r["t"]):int(r["R"]) for r in read(ROOT/"locked/refresh.csv.gz")}
    for r in read(ROOT/"locked/calls.csv"):
        t = int(r["t"])
        signs = {name:int(r[name]) for name in ARMS}
        signs["R"] = refresh.pop(t)
        rows[t] = (r["window"],r["clock"],signs)
    check(not refresh and len(rows)==1564,"date coverage")
    return rows


def record(q,d,mode,fund,flag):
    x = scored(q,d,mode,flag,fund)
    x["issued"],x["d"] = int(bool(d)),d
    for side,label in [(d,"entry"),(-d,"end")]:
        if mode=="aggressive" and not side:
            x[label],x[label+"_ms"] = 0,0
            continue
        stem = label+("" if mode=="first" else "_buy" if side==1 else "_sell")
        x[label],x[label+"_ms"] = q[stem],q[stem+"_ms"]
    if mode=="first":
        h,k = q["hit_sec"],q["first_side"]
        opportunity = bool(300<=h<1800 and k and q["entry"])
        early = opportunity and q["pre_sec"]==-1
        refreshed = opportunity and q["lag"]==390 and q["refresh_pre_sec"]==-1
        x.update({col:q[col] for col in NOMINAL})
        x.update(no_entry=int(not q["entry"]),no_touch=int(q["entry"]>0 and h<0),
                 decisive=int(bool(k and q["entry"])),available_lead=int(early),
                 reset_available=int(refreshed),reset_lead=int(refreshed and k==d),
                 lead=int(early and k==d),right_after_opposite=int(x["right"] and k*d==-1),
                 first_then_wrong=int(k*d==1 and x["truth"]*d==-1),
                 lead_then_wrong=int(early and k*d==1 and x["truth"]*d==-1))
    return x


def ratio(a,b):
    return a/b if b else None


def audit_values(row,r,ignore=()):
    for col,v in row.items():
        if col in ignore:
            continue
        check(col in r,col)
        same(col,v,r[col])


def add(bucket,x):
    for k,v in x.items():
        if v is not None:
            bucket[k] += v


def ledger(folder,mode,events,quotes,flags,fund,cache):
    names = ("ledger.csv.gz","summary.csv") if mode=="first" else ("aggressive.csv.gz","cost-check.csv")
    pending = {(t,k,name) for t in events for k in LAGS for name in ARMS+(["R"] if k==390 else [])}
    n = len(pending)
    totals = defaultdict(Counter)
    for row in read(folder/names[0]):
        t,k,name = int(row["t"]),int(row["lag"]),row["method"]
        pending.remove((t,k,name))
        window,clock,signs = events[t]
        check((row["window"],row["clock"],row["month"],row["mode"])==
              (window,clock,month(t),mode),"key")
        side = signs[name]
        raw = quotes[t,k]
        x = record(raw,side,mode,fund,flags[t])
        audit_values(row,x,{"window","clock","month","t","lag","method","mode"})
        if mode=="first" and k in (180,360,390):
            cache[t,k,name] = x
        groups = ["all"]+(["long"] if side==1 else ["short"] if side==-1 else [])
        if not flags[t]:
            groups.append("clean")
        for tag in groups:
            add(totals[window,clock,name,k,tag],x)
    check(not pending,names[0])
    groups = len(totals)
    for r in read(folder/names[1]):
        key = (r["window"],r["clock"],r["method"],int(r["lag"]),r["group"])
        x = totals.pop(key)
        sent = x["n"]-x["zero"]
        x.update(dict(sent=sent,accuracy=ratio(x["right"],sent),
                 per_calendar=ratio(x["right"],x["n"])))
        if mode=="first":
            x["touch_per_signal"] = ratio(x["first_correct"],sent)
            x["conditional"] = ratio(x["first_correct"],x["decisive"])
            x["lead_per_signal"] = ratio(x["lead"],sent)
            x["before_given_opportunity"] = ratio(x["lead"],x["available_lead"])
        for name in AVERAGES:
            x[name] = ratio(x[name],x["priced"])
        audit_values(r,x,{"window","clock","method","lag","group"})
    check(not totals,names[1])
    return n,groups


def timing(events,calc,folder):
    monthly = defaultdict(Counter)
    together = defaultdict(Counter)
    for t,(window,clock,out) in events.items():
        for name in ARMS:
            a,b = (calc[t,k,name] for k in (180,360))
            h = {k:a[k] for k in ("n","issued","longs","shorts")}
            h["joint_possible"] = int(a["available_lead"] and b["available_lead"]
                                      and a["first_side"]==b["first_side"])
            h.update({"both_"+col:int(a[col] and b[col]) for col in TARGETS})
            groups = ["all"]+(["long"] if out[name]==1 else ["short"] if out[name]==-1 else [])
            for tag in groups:
                add(together[window,clock,name,tag],h)
            for k,z in [(180,a),(360,b)]:
                h.update({col+"_"+str(k):z[col] for col in TARGETS+
                          ["available_lead","priced","net_bp","stress_bp"]})
            add(monthly[window,clock,name,month(t)],h)
    counts = [v["issued"] for key,v in monthly.items() if key[:3]==("primary","15:50","W")]
    sizes = len(monthly),len(together)
    for r in read(folder/"monthly.csv"):
        x = monthly.pop((r["window"],r["clock"],r["method"],r["month"]))
        for lag in ("180","360"):
            if not x["priced_"+lag]:
                x["net_bp_"+lag] = x["stress_bp_"+lag] = None
        audit_values(r,x,{"window","clock","method","month"})
    for r in read(folder/"paired.csv"):
        x = together.pop((r["window"],r["clock"],r["method"],r["group"]))
        x["months"] = 30 if r["window"]=="primary" else 6
        x["per_month"] = x["issued"]/x["months"]
        x["correct_given_joint"] = ratio(x["both_lead"],x["joint_possible"])
        audit_values(r,x,{"window","clock","method","group"})
    check(not monthly and not together and len(counts)==30,"pair coverage")
    return sizes,counts


def changes(events,calc,folder):
    base = defaultdict(Counter)
    left = set(events)
    for row in read(folder/"late.csv.gz"):
        t = int(row["t"])
        left.remove(t)
        w,c,_ = events[t]
        check((w,c,month(t))==(row["window"],row["clock"],row["month"]),"late date")
        x,y = calc[t,390,"W"],calc[t,390,"R"]
        r = dict(n=1,changed=int(x["d"]!=y["d"]),fixed=int(y["right"]>x["right"]),
                 broke=int(y["right"]<x["right"]),latest_only_misses=x["issued"],
                 old_only_lead=int(x["lead"]>y["lead"]),new_only_lead=int(y["lead"]>x["lead"]))
        r["other"] = r["changed"]-r["fixed"]-r["broke"]
        for code,v in [("W",x),("R",y)]:
            r.update({code+"_"+k:z for k,z in v.items()})
        audit_values(row,r,{"window","clock","month","t"})
        add(base[w,c],r)
    for row in read(folder/"changes.csv"):
        audit_values(row,base.pop((row["window"],row["clock"])),{"window","clock"})
    check(not base and not left,"refresh")
    summary = defaultdict(Counter)
    for t,(w,c,_) in events.items():
        for k in (180,360):
            a = calc[t,k,"W"]
            for name in ARMS[1:]:
                b = calc[t,k,name]
                changed = int(a["d"]!=b["d"])
                for goal in ("right","first_correct","lead"):
                    y = a[goal]-b[goal]
                    r = dict(n=1,different=changed,same=1-changed,gain=int(y>0),loss=int(y<0),
                             other=changed-abs(y),net=y,retained=a[goal]*b[goal])
                    add(summary[w,c,k,name,goal],r)
    sets = len(summary)
    for row in read(folder/"substitutions.csv"):
        key = row["window"],row["clock"],int(row["lag"]),row["reference"],row["metric"]
        audit_values(row,summary.pop(key),{"window","clock","lag","reference","metric"})
    check(not summary,"pairs")
    return sets


def target(folder,events,calc,months):
    t = [k for k,v in events.items() if v[:2]==("primary","15:50")]
    ends,hits = {},{}
    counts = {"all":sum(months)}
    correct = True
    for k in (180,360):
        sample = [calc[i,k,"W"] for i in t]
        hits[str(k)] = sum(x["first_correct"] for x in sample)
        for side,code in [(1,"long"),(-1,"short")]:
            g = [x["right"] for x in sample if x["d"]==side]
            counts[code] = len(g)
            ends[str(k)+"_"+code] = sum(g)
            correct &= sum(g)*10>=7*len(g)
    frequency = sum(months)>=600
    has_side = min(counts.values())>=100
    barrier = all(v*10>=7*sum(months) for v in hits.values())
    goal = dict(clock="15:50",method="W",calendar_months=len(months),slots=len(t),issued=counts,
                monthly_mean=sum(months)/30,minimum=min(months),maximum=max(months),
                months_at_twenty=sum(n>=20 for n in months),end_correct=ends,touch_correct=hits,
                frequency_met=frequency,side_size_met=has_side,side_end_accuracy_met=correct,
                touch_accuracy_met=barrier,all_count_targets_met=frequency and has_side and correct and barrier)
    check(goal==json.loads((folder/"targets.json").read_text()),"registered decision")


def run(market,folder,dest):
    verify("CODE","LOCK","SCORE_CODE")
    events = votes()
    quotes = mapping(market/"quotes.csv.gz",["t","lag"])
    flags = {int(r["t"]):int(r["flag"]) for r in read(market/"quality.csv")}
    check(set(flags)==set(events) and len(quotes)==len(events)*len(LAGS),"scope")
    data = {}
    cash = Funding()
    rows,pieces = ledger(folder,"first",events,quotes,flags,cash,data)
    extra,costs = ledger(folder,"aggressive",events,quotes,flags,cash,data)
    (monthly,paired),months = timing(events,data,folder)
    moves = changes(events,data,folder)
    target(folder,events,data,months)
    report = dict(dates=len(events)//2,marks=rows,aggressive=extra,groups=pieces+costs,
                  direction_changes=moves,late_checks=len(events),monthly=monthly,
                  paired=paired,errors=0)
    dump(report,dest)
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
