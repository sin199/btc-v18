"""Grade the fixed reversal and all paired controls on the pre-training calendar."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from .sources import HERE, MONTHS
from ..design import verify, check, dump, save
from ..comparison import interval

POLICIES = ("fade50","trend50","long","short")
METRICS = ("end_ok","first_ok","lead_ok")
KEYS = ["clock","lag","method"]
FLAGS = ["sent","up","down","priced","end_ok","first_ok","opposite","unresolved",
         "available","lead_ok","lead_wrong","lead_silent","missed","outside","positive",
         "positive15","pre_move","flag"]
RETURNS = ["gross_bp","net_bp","stress_bp"]


def grade(panel):
    d = panel.d
    valid = (panel.entry>0)&(panel.end>0)
    first = panel.first_side.where(panel.entry>0,0)
    truth = np.sign(panel.end-panel.entry).where(valid,0)
    sent = d!=0
    pre = panel.pre_sec>=0
    opportunity = ~pre & (first!=0) & panel.hit_sec.between(300,1799)
    hit = first*d==1
    other = first*d==-1
    priced = valid & sent
    x = panel.entry.where(priced)
    y = panel.end.where(priced)
    gross = d*(y-x)*10000/x
    net = gross-7*(x+y)/x
    stress = gross-15*(x+y)/x
    flags = dict(sent=sent,up=d==1,down=d==-1,priced=priced,end_ok=d*truth==1,
                 first_ok=hit,opposite=other,unresolved=sent & (first==0),available=opportunity,
                 lead_ok=opportunity & hit,lead_wrong=opportunity & other,
                 lead_silent=opportunity & ~sent,missed=opportunity & ~hit,
                 outside=~opportunity,positive=net>0,positive15=stress>0,pre_move=pre)
    out = panel[["day","clock","lag","method","t","d","flag"]].copy()
    out["month"] = out.day.str[:7]
    for key,value in flags.items():
        out[key] = value.astype(int)
    out = out.assign(truth=truth.astype(int),first=first.astype(int),
                     gross_bp=gross,net_bp=net,stress_bp=stress)
    check((out.first_ok+out.opposite+out.unresolved==out.sent).all(),"first outcomes")
    check((out.lead_ok+out.lead_wrong+out.lead_silent+out.outside==1).all(),"opportunity split")
    return out


def ledger(market):
    roster = pd.read_csv(HERE/"locked/calls.csv")
    q = pd.read_csv(market/"quotes.csv.gz")
    qual = pd.read_csv(market/"quality.csv")
    check(q.groupby("t").size().eq(2).all() and set(q.lag)=={180,360} and
          set(q.t)==set(roster.t)==set(qual.t) and not q.duplicated(["t","lag"]).any(),"panel")
    data = roster.merge(q,on="t",validate="1:m").merge(qual[["t","flag"]],on="t",validate="m:1")
    fees = pd.read_csv(HERE/"locked/settlements.csv")["at"].to_numpy()
    check(np.array_equal(np.searchsorted(fees,data.t),np.searchsorted(fees,data.t+2220000,"right")),
          "unpriced funding")
    outputs = []
    for name,d in zip(POLICIES,[data.side,-data.side,abs(data.side),-abs(data.side)],strict=True):
        outputs.append(grade(data.assign(method=name,d=d)))
    frame = pd.concat(outputs).sort_values(KEYS+["t"],ignore_index=True)
    check(len(frame)==8000,"ledger row count")
    return frame


def summarise(data,calendar=False):
    rows = []
    for period in (["monthly"] if calendar else ["all","2020","2021"]):
        book = data if period in ("all","monthly") else data[data.month.str.startswith(period)]
        groups = [("all",book)]
        if not calendar:
            groups.extend([("long",book[book.d==1]),("short",book[book.d==-1]),
                           ("clean",book[book.flag==0])])
        for tag,g in groups:
            idx = KEYS+(["month"] if calendar else [])
            table = g.groupby(idx,sort=True)
            totals = table[FLAGS].sum().join(table[RETURNS].mean())
            totals["n"] = table.size()
            for metric in METRICS:
                totals[metric+"_per_sent"] = totals[metric]/totals.sent.replace(0,np.nan)
            totals["conditional"] = totals.first_ok/(totals.first_ok+totals.opposite).replace(0,np.nan)
            rows.append(totals.assign(period=period,group=tag).reset_index())
    return pd.concat(rows,ignore_index=True)


def paired(data):
    # One draw indexes a whole UTC month across both delivery assumptions and both clocks.
    rng = np.random.Generator(np.random.PCG64(21451))
    k = len(MONTHS)
    w = np.eye(k,dtype=int)[rng.integers(k,size=(20000,k))].sum(1)
    out = []
    for lag,g in data.groupby("lag"):
        arms = {name:h.set_index("day") for name,h in g[g.clock=="15:50"].groupby("method")}
        main = arms["fade50"]
        earlier = g[(g.clock=="14:50")&(g.method=="fade50")].set_index("day")
        require = list(POLICIES[1:])+["coin"]
        check(earlier.index.equals(main.index) and main.index.is_unique and
              all(a.index.equals(main.index) for a in arms.values()),"date pairing")
        coins = dict(end_ok=(main.truth!=0),first_ok=(main["first"]!=0),lead_ok=main.available)
        for goal in METRICS:
            values = pd.DataFrame({name:z[goal] for name,z in arms.items()})
            values["coin"] = .5*main.sent*coins[goal]
            values["earlier_clock"] = earlier[goal]
            daily = values.groupby(main.month)
            check(daily.size().index.tolist()==MONTHS,"month coverage")
            draws = pd.DataFrame((w@daily.sum().to_numpy())/(w@daily.size().to_numpy())[:,None],
                                  columns=values.columns)
            fixed = values.mean()
            draws["best_same"] = draws[require].max(axis=1)
            fixed["best_same"] = fixed[require].max()
            draws["level"],fixed["level"] = 0,0
            for ref in ["level",*require,"best_same","earlier_clock"]:
                out.append(dict(lag=lag,metric=goal,reference=ref,days=len(main),
                                **interval(fixed.fade50-fixed[ref],draws.fade50-draws[ref])))
    return pd.DataFrame(out)


def decision(table):
    x = table[(table.clock=="15:50")&(table.method=="fade50")&(table.period=="all")]
    end = x[x.group.isin(["long","short"])]
    total = x[x.group=="all"]
    check(len(end)==4 and len(total)==2 and total.sent.nunique()==1,"registered evaluation")
    sent = int(total.sent.iloc[0])
    values = dict(months=23,issued=sent,rate=sent/23,minimum_side=int(end.sent.min()),
                  min_required=460,side_required=77,quantity=sent>=460,
                  sides=bool((end.sent>=77).all()),endpoint=bool((end.end_ok*10>=end.sent*7).all()),
                  first_touch=bool((total.first_ok*10>=total.sent*7).all()))
    values["passed_counts"] = all(values[k] for k in ("quantity","sides","endpoint","first_touch"))
    return values


def run(market,dest):
    verify("HISTORY_GRADE_CODE","HISTORY_LOCK","HISTORY_PRICE_CHECK")
    data = ledger(market)
    summary = summarise(data)
    monthly = summarise(data,True)
    contrasts = paired(data)
    reg = decision(summary)
    dest.mkdir()
    for name,x in [("ledger.csv.gz",data),("summary.csv",summary),
                   ("monthly.csv",monthly),("comparison.csv",contrasts)]:
        save(x,dest/name)
    dump(reg,dest/"targets.json")
    print(reg)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
