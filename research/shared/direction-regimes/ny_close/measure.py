"""Direction and receipt diagnostics. Amounts use actual event times and entry notional."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from paired_impact.grade import points, COSTS, COUNTS
from paired_impact.early.evaluate import mark, PATH

from .design import ROOT, ARMS, MAIN, LAGS, check, verify, save, dump

IDX = ["window","clock","method"]
GROUP = IDX+["lag"]
BASIS = ["right","first_correct","lead","early","decisive","positive","stress_positive"]
ADDITIONAL = ["available_lead","reset_available","reset_lead"]


def proposals():
    base = pd.read_csv(ROOT/"locked/calls.csv")
    late = pd.read_csv(ROOT/"locked/refresh.csv.gz",usecols=["t","R"])
    raw = base.merge(late,on="t",validate="1:1")
    check(raw.t.equals(base.t),"unchanged date order")
    return raw.melt(id_vars=["window","clock","t"],value_vars=list(ARMS)+["R"],
                    var_name="method",value_name="d")


def prepare(market):
    q = pd.read_csv(market/"quotes.csv.gz")
    issues = pd.read_csv(market/"quality.csv")
    candidates = proposals()
    check(not q.duplicated(["t","lag"]).any() and q.groupby("t").size().eq(len(LAGS)).all()
          and set(q.lag)==set(LAGS) and set(q.t)==set(candidates.t)==set(issues.t),"quote grid")
    panel = candidates.merge(q,on="t")
    panel = panel[(panel.method!="R")|(panel.lag==390)]
    panel = panel.merge(issues[["t","flag"]],on="t",validate="m:1")
    check(len(panel)==len(issues)*(len(ARMS)*len(LAGS)+1),"unpriced time")
    return panel.assign(issued=panel.d.ne(0)).sort_values(GROUP+["t"],ignore_index=True)


def values(panel):
    first = mark(panel)
    first["pre_sec"] = panel.pre_sec
    first["refresh_pre_sec"] = panel.refresh_pre_sec
    first["available_lead"] = (~first.pre_move)&first.hit_sec.between(300,1799)&first.decisive
    first["reset_available"] = (first.lag==390)&(first.refresh_pre_sec<0)&first.hit_sec.between(
        300,1799)&first.decisive
    first["reset_lead"] = first.reset_available & first.first_correct
    check((first.lead==(first.available_lead & first.first_correct)).all(),"definition of lead")
    aggr = points(panel,"aggressive")
    for table in (first,aggr):
        table["month"] = pd.to_datetime(table.t,unit="ms",utc=True).dt.strftime("%Y-%m")
        check(not table.duplicated(GROUP+["t"]).any() and
              (table.priced==(table.issued&~table.missing)).all(),"accounting partition")
    return first,aggr


def divide(k,n):
    return k/n.replace(0,np.nan)


def summary(z):
    rows = []
    path = "lead" in z.columns
    fields = list(COUNTS)+([*PATH,*ADDITIONAL] if path else [])
    for tag,mask in [("all",z.d.notna()),("long",z.d==1),("short",z.d==-1),("clean",z.flag==0)]:
        part = z[mask]
        g = part.groupby(GROUP,sort=True)
        totals = g[fields].sum().join(g[COSTS].mean())
        if path:
            # A silent slot can have a price path, but is never a sent signal.
            sent = part[part.issued].groupby(GROUP)[[*PATH,*ADDITIONAL]].sum()
            totals[[*PATH,*ADDITIONAL]] = sent.reindex(totals.index,fill_value=0)
        a = totals.reset_index()
        a["sent"] = a.n-a.zero
        a["group"] = tag
        a["accuracy"] = divide(a.right,a.sent)
        a["per_calendar"] = a.right/a.n
        if path:
            a["touch_per_signal"] = divide(a.first_correct,a.sent)
            a["conditional"] = divide(a.first_correct,a.decisive)
            a["lead_per_signal"] = divide(a.lead,a.sent)
            a["before_given_opportunity"] = divide(a.lead,a.available_lead)
        rows.append(a)
    return pd.concat(rows,ignore_index=True)


def pair(z):
    cols = IDX+["month","t","d","issued"]
    def at(k):
        x = z[z.lag==k]
        unit = x.set_index(cols)
        fields = BASIS+["first_side","available_lead","truth","priced","net_bp","stress_bp"]
        return unit[fields].add_suffix("_"+str(k))
    a,b = map(at,MAIN)
    check(a.index.equals(b.index),"unchanged calls at two delays")
    m = a.join(b,validate="1:1").reset_index()
    m["n"],m["longs"],m["shorts"] = 1,m.d==1,m.d==-1
    m["joint_possible"] = m.available_lead_180 & m.available_lead_360 & (
        m.first_side_180==m.first_side_360)
    for name in BASIS:
        m["both_"+name] = m[name+"_180"]&m[name+"_360"]
    check((~m.both_lead|m.joint_possible).all(),"both lead")
    return m


def calendar(m):
    group = IDX+["month"]
    fields = ["n","issued","longs","shorts","joint_possible"]+["both_"+k for k in BASIS]
    for s in ["180","360"]:
        fields += [k+"_"+s for k in BASIS+["available_lead","priced","net_bp","stress_bp"]]
    result = m.groupby(group)[fields].sum().reset_index()
    for s in ["180","360"]:
        for k in ["net_bp","stress_bp"]:
            result.loc[result["priced_"+s]==0,k+"_"+s] = np.nan
    return result


def joint(z):
    data = pair(z)
    grouped = []
    for tag,rows in [("all",data),("long",data[data.d==1]),("short",data[data.d==-1])]:
        g = rows.groupby(IDX)
        a = g[["n","issued","longs","shorts","joint_possible"]+["both_"+k for k in BASIS]].sum()
        a["months"] = [30 if key[0]=="primary" else 6 for key in a.index]
        a["per_month"] = a.issued/a.months
        a["correct_given_joint"] = divide(a.both_lead,a.joint_possible)
        grouped.append(a.reset_index().assign(group=tag))
    return calendar(data),pd.concat(grouped,ignore_index=True)


def late_review(z):
    k = ["window","clock","month","t"]
    fields = ["d","issued","truth","right","first_correct","lead","reset_lead",
              "positive","entry","end","first_side","net_bp","stress_bp"]
    def late(name):
        x = z[(z.lag==390)&(z.method==name)]
        return x.set_index(k)[fields].add_prefix(name+"_")
    both = late("W").join(late("R"),validate="1:1").reset_index()
    for key in ("entry","end","truth","first_side"):
        check(both["W_"+key].equals(both["R_"+key]),"different reference")
    both["changed"] = both.W_d!=both.R_d
    both["fixed"] = both.R_right & ~both.W_right
    both["broke"] = both.W_right & ~both.R_right
    both["other"] = both.changed&~(both.fixed|both.broke)
    both["old_only_lead"] = both.W_lead&~both.R_lead
    both["new_only_lead"] = both.R_lead&~both.W_lead
    both["n"] = 1
    # Each original :50 alert is missed at :50 if published one second late.
    # Without a cursor, :55 only asks for the newest available minute.
    both["latest_only_misses"] = both.W_issued
    fields = ["n","changed","fixed","broke","other","old_only_lead","new_only_lead",
              "latest_only_misses"]+[p+"_"+s for p in ("W","R")
              for s in ["issued","right","first_correct","lead","reset_lead","positive"]]
    totals = both.groupby(["window","clock"])[fields].sum().reset_index()
    check((totals.changed==totals.fixed+totals.broke+totals.other).all(),"change splits")
    return both,totals


def substitutions(z):
    """Attribute the paired score difference to changed same-time decisions."""
    out = []
    for (w,clock,lag),unit in z[z.lag.isin(MAIN)].groupby(["window","clock","lag"]):
        base = unit[unit.method=="W"].set_index("t")
        for name in ARMS[1:]:
            alt = unit[unit.method==name].set_index("t")
            check(base.index.equals(alt.index) and base.truth.equals(alt.truth),"paired references")
            diff = base.d!=alt.d
            for score in ("right","first_correct","lead"):
                gain = (base[score]&~alt[score])
                lost = (alt[score]&~base[score])
                check(((~gain&~lost)|diff).all(),"unexplained change")
                out.append(dict(window=w,clock=clock,lag=lag,reference=name,metric=score,
                    n=len(diff),different=diff.sum(),same=(~diff).sum(),gain=gain.sum(),
                    loss=lost.sum(),other=(diff&~gain&~lost).sum(),net=gain.sum()-lost.sum(),
                    retained=(base[score]&alt[score]).sum()))
    return pd.DataFrame(out)


def rule_table(summary,monthly):
    a = summary[(summary.clock=="15:50")&(summary.method=="W")&
                summary.lag.isin(MAIN)&(summary.window=="primary")].set_index(["lag","group"])
    months = monthly[(monthly.clock=="15:50")&(monthly.window=="primary")&(monthly.method=="W")]
    check(len(months)==30,"calendar gaps")
    counts = {k:int(a.loc[180,k].sent) for k in ("all","long","short")}
    terminal = {f"{lag}_{side}":int(a.loc[lag,side].right) for lag in MAIN for side in ("long","short")}
    hit = {str(lag):int(a.loc[lag,"all"].first_correct) for lag in MAIN}
    monthly_goal = counts["all"]>=600
    balanced = min(counts["long"],counts["short"])>=100
    accurate = all(10*n>=7*counts[key.split("_")[1]] for key,n in terminal.items())
    direction = all(n*10>=counts["all"]*7 for n in hit.values())
    return dict(clock="15:50",method="W",calendar_months=30,
        slots=int(months.n.sum()),issued=counts,monthly_mean=counts["all"]/30,
        months_at_twenty=int((months.issued>=20).sum()),minimum=int(months.issued.min()),
        maximum=int(months.issued.max()),end_correct=terminal,touch_correct=hit,
        frequency_met=monthly_goal,side_size_met=balanced,side_end_accuracy_met=accurate,
        touch_accuracy_met=direction,all_count_targets_met=monthly_goal and balanced and accurate and direction)


def run(market,dest):
    verify("CODE","LOCK","FORECAST_CHECK","QUOTE_CODE","SCORE_CODE","PRICE_CHECK")
    first,aggr = values(prepare(market))
    main = summary(first)
    monthly,pairs = joint(first)
    later,changes = late_review(first)
    decision = rule_table(main,monthly)
    dest.mkdir(exist_ok=False)
    for name,f in [("ledger.csv.gz",first),("aggressive.csv.gz",aggr),("summary.csv",main),
                   ("cost-check.csv",summary(aggr)),("monthly.csv",monthly),("paired.csv",pairs),
                   ("late.csv.gz",later),("changes.csv",changes),
                   ("substitutions.csv",substitutions(first))]:
        save(f,dest/name)
    dump(decision,dest/"targets.json")
    print(decision)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
