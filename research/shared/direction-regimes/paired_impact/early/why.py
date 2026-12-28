"""Post-lock decomposition. No returned observation can be used to select a candidate."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from ..base import check, save, dump
from .evaluate import months
from .learn import PHASE


def classify(ledger):
    arms = ledger[ledger.method.isin(["S","O","F"])]
    keys = ["window","method","t","d"]
    a,b = [arms[arms.lag==lag].set_index(keys) for lag in (180,360)]
    check(a.index.equals(b.index) and a.index.is_unique,"pair identifiers")
    classes = np.select([a.no_entry|b.no_entry, a.pre_move|b.pre_move, a.fast|b.fast,
                         ~a.decisive|~b.decisive, a.first_side!=b.first_side],
                        ["no_entry","already_moved","too_fast","ambiguous_or_no_touch","opposite_labels"],
                        default="opportunity")
    frame = a[[]].copy()
    frame["category"] = classes
    frame["opportunity"] = classes=="opportunity"
    frame["both_lead"] = a.lead&b.lead
    frame["both_early"] = a.early&b.early
    frame["missed_sign"] = frame.opportunity&~frame.both_lead
    frame["both_end"] = a.right&b.right
    frame["would_be_up"] = (a.first_side==1)&frame.opportunity
    frame["would_be_down"] = (a.first_side==-1)&frame.opportunity
    frame = frame.reset_index().assign(n=1)
    check(((frame.d==1)|(frame.d==-1)).all() and
          (frame.both_lead==(((frame.d==1)&frame.would_be_up)|
                             ((frame.d==-1)&frame.would_be_down))).all(),"realized target")
    return frame


def expand(samples,method):
    n,q,ok = samples
    supply = q/n
    accuracy = ok/np.where(q>0,q,np.nan)
    return dict(method=method,supply=supply,accuracy=accuracy,total=ok/n)


def differences(prices,w):
    s = prices["S"]
    for name in ("O","F"):
        f = prices[name]
        x,y = s["supply"],s["accuracy"]
        a,b = f["supply"],f["accuracy"]
        timing = (x-a)*(y+b)/2
        sign = (y-b)*(x+a)/2
        diff = s["total"]-f["total"]
        valid = np.isfinite(sign)
        np.testing.assert_allclose((timing+sign)[valid],diff[valid],rtol=1e-12,atol=1e-12)
        n_missing = int((~valid[1:]).sum())
        row = dict(window=w,reference=name,change=diff[0],timing=timing[0],conditional_sign=sign[0],
                   resamples=len(diff)-1,empty=n_missing)
        for k,metric in (("timing",timing),("conditional_sign",sign)):
            bounds = np.quantile(metric[1:],[.025,.975]) if len(metric)>1 and not n_missing else (np.nan,np.nan)
            row[k+"_low"],row[k+"_high"] = bounds
        yield row


def aggregate(frame):
    rows,attribution = [],[]
    for w in PHASE:
        dates = months(w)
        count = len(dates)
        rng = np.random.default_rng(28122624)
        draw = rng.integers(0,count,(20000 if w=="primary" else 0,count))
        rates = {}
        for m in "SOF":
            g = frame[(frame.window==w)&(frame.method==m)]
            stamp = pd.to_datetime(g.t,unit="ms",utc=True).dt.strftime("%Y-%m")
            block = g.groupby(stamp)[["n","opportunity","both_lead"]].sum().reindex(dates,fill_value=0)
            matrix = block.to_numpy(dtype=np.int64)
            reps = np.vstack([matrix.sum(0),matrix[draw].sum(1)])
            rates[m] = expand(reps.T,m)
            for name,mask in (("all",g.d!=0),("long",g.d==1),("short",g.d==-1)):
                a = g[mask]
                counts = {k:int((a.category==k).sum()) for k in
                         ["no_entry","already_moved","too_fast","ambiguous_or_no_touch","opposite_labels","opportunity"]}
                check(sum(counts.values())==len(a),"full denominator")
                limit = counts["opportunity"]
                complete = int(a.both_lead.sum())
                rows.append(dict(window=w,method=m,group=name,n=len(a),**counts,
                        opportunity_up=int(a.would_be_up.sum()),opportunity_down=int(a.would_be_down.sum()),
                        both_lead=complete,wrong=int(a.missed_sign.sum()),both_early=int(a.both_early.sum()),
                        both_end=int(a.both_end.sum()),opportunity_rate=limit/len(a),
                        conditional_rate=complete/limit if limit else np.nan,realized_rate=complete/len(a)))
        attribution.extend(differences(rates,w))
    return pd.DataFrame(rows),pd.DataFrame(attribution)


def proxy(market,ledger):
    labels = pd.read_csv(market/"targets.csv.gz")
    rows = ledger[ledger.method.isin(["S","O","F"])&ledger.lag.isin([180,360])].merge(
        labels,on=["t","lag"],validate="m:1")
    check((rows.lead==(rows.trade==rows.d)).all() and (rows.pre_move==rows.before_trade).all(),
          "target definition")
    rows["minute_only"] = rows.proxy.ne(0)&rows.trade.eq(0)
    rows["trade_only"] = rows.proxy.eq(0)&rows.trade.ne(0)
    rows["direction_conflict"] = (rows.proxy*rows.trade==-1)
    rows["proxy_hit"] = rows.proxy.eq(rows.d)
    rows["after_ten_seconds"] = rows.valid_kline&~rows.valid_trade
    rows["before_disagreement"] = rows.before_min!=rows.before_trade
    rows["opening_disagreement"] = rows.valid_kline!=rows.valid_trade
    check((rows.changed==(rows.minute_only|rows.trade_only|rows.direction_conflict)).all(),"changes")
    fields = ["n","valid_kline","valid_trade","changed","minute_only","trade_only","direction_conflict",
              "same_minute","opening_disagreement","after_ten_seconds","before_disagreement","proxy_hit","lead"]
    return rows.groupby(["window","method","lag"])[fields].sum().reset_index()


def run(market,result,out):
    r = pd.read_csv(result/"ledger.csv.gz")
    table = classify(r)
    totals,attr = aggregate(table)
    reference = pd.read_csv(result/"frequency.csv").set_index(["window","method"])
    all_rows = totals[totals.group=="all"].set_index(["window","method"])
    for col in ("n","both_lead","both_early"):
        np.testing.assert_array_equal(all_rows[col],reference.loc[all_rows.index,col])
    out.mkdir(parents=True,exist_ok=False)
    save(table,out/"each.csv.gz")
    save(totals,out/"limits.csv")
    save(attr,out/"effects.csv")
    save(proxy(market,r),out/"proxy.csv")
    print(all_rows[["n","opportunity","both_lead","wrong","both_early","both_end"]].to_string())
    print(attr.to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
