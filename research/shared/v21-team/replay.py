"""Frozen four-hour V21 decision grid, no broker or network access."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from market import CROSS, EARLY, HISTORY, STEP, SLOT, END, inputs_ok, load, tick
from regime import classify
from direction import decide
from entry import confirm
from risk_exit import simulate

MODELS = ("Raw","Gate","Wait","DirectRisk","Team","Delay")
KEY = ["venue","i","model"]


def export(table,path):
    compression = dict(method="gzip",compresslevel=5,mtime=0) if path.suffix==".gz" else None
    table.to_csv(path,index=False,float_format="%.15g",compression=compression)


def decision_grid(venue,bars):
    states = classify(bars)
    dt = states.join(decide(bars,states)).reset_index()
    dt["venue"] = venue
    dt["t"] = bars.t.to_numpy()[dt.i]+STEP
    dt["close"] = bars.c.to_numpy()[dt.i]
    first = EARLY if venue=="bn" else CROSS
    dt = dt[(dt.t>=first)&(dt.t<END)].copy()
    np.testing.assert_array_equal(dt.t,np.arange(first,END,48*STEP))
    assert (dt.side.eq(0)|dt.side.eq(dt.raw_side)).all() and "warmup" not in set(dt.regime)
    dt["period"] = np.where(dt.t<HISTORY,"early","history") if venue=="bn" else "transfer"
    answers = [confirm(bars,r.i,r.side,r.regime) if r.side else (None,"filtered")
               for r in dt.itertuples()]
    dt["j"] = pd.array([v[0] for v in answers],dtype="Int64")
    dt["entry_reason"] = [v[1] for v in answers]
    dt["confirmed_ms"] = dt.t + (dt.j-dt.i)*STEP
    assert not set(dt.entry_reason).intersection(["warmup","bad_data","pending"])
    return dt


def after_cost(entry,px,side,fee,slip):
    actual_entry = entry*(1+side*slip/10000)
    actual_exit = px*(1-side*slip/10000)
    return (side*10000*(actual_exit-actual_entry)-fee*(actual_entry+actual_exit))/entry


def account(bars,slots,base,side,start,path):
    x = bars.o.iat[start]
    begin = int(bars.t.iat[start])
    due = (begin//SLOT+1)*SLOT
    parts = []
    for n,leg in enumerate(path["legs"]):
        px,wt,j = leg["price"],leg["weight"],leg["j"]
        when = int(bars.t.iat[j])+STEP*(leg["at"]=="close")
        last = when+(STEP-1 if leg["at"]=="intrabar" else 0)
        assert begin<=when<=last<=base["t"]+48*STEP and last<due+SLOT
        assert bars.v.iat[j]>0
        payment,source = 0.,"none"
        if due<=last:
            rate,mark,source = slots.get(due,(np.nan,np.nan,"missing"))
            payment = -10000*side*rate*mark/x
        parts.append(dict(**base,leg=n+1,**leg,exit_ms=when,exit_end_ms=last,mark_source=source,
                          funding=payment*wt))
    assert sum(v["weight"] for v in parts)==1
    price = sum(v["price"]*v["weight"] for v in parts)
    fund = sum(v["funding"] for v in parts)
    net = after_cost(x,price,side,5,2)
    stress = after_cost(x,price,side,10,5)
    fields = {k:path[k] for k in ("initial","target","be","distance","ambiguous") if k in path}
    fill = dict(status="fill",start=start,entry_ms=begin,entry=x,avg_exit=price,
                exit_end_ms=parts[-1]["exit_end_ms"],reason=parts[-1]["reason"],
                half=int(len(parts)>1),moves=len(path["moves"]),gross=10000*side*(price/x-1),
                net=net,funding=fund,funded=net+fund,stress=stress,stress_funded=stress+fund,**fields)
    return fill,parts


def evaluate(venue,bars,slots):
    grid = decision_grid(venue,bars)
    book,parts,updates = [],[],[]
    for r in grid.itertuples():
        for model in MODELS:
            side = r.raw_side if model=="Raw" else r.side
            wait = model in ("Wait","Team","Delay")
            managed = model in ("DirectRisk","Team","Delay")
            base = dict(venue=venue,i=r.i,t=r.t,model=model)
            row = dict(**base,period=r.period,regime=r.regime,side=side,raw_side=r.raw_side)
            book.append(row)
            if not side or (wait and pd.isna(r.j)):
                row.update(status="skip",reason=r.gate_reason if not side else r.entry_reason)
                continue
            start = int(r.j if wait else r.i)+2+int(model=="Delay")
            row["start"] = start
            end = r.i+48
            try:
                if bars.v.iat[start]<=0:
                    raise ValueError("untradable_entry")
                if managed:
                    path = simulate(bars,r.i,start,side,r.regime,tick(venue,r.t))
                elif bars.v.iat[end]<=0:
                    raise ValueError("untradable_expiry")
                else:
                    path = dict(legs=[dict(j=end,price=bars.c.iat[end],weight=1.,
                                          reason="expiry",at="close")],moves=[])
            except ValueError as err:
                if str(err) not in ("untradable_expiry","untradable_entry"):
                    raise
                row.update(status="missing",reason=str(err))
                continue
            result,legs = account(bars,slots,base,side,start,path)
            row.update(result)
            parts.extend(legs)
            updates.extend(dict(**base,**v) for v in path["moves"])
    df = pd.DataFrame(book)
    assert not df.duplicated(KEY).any() and len(df)==len(grid)*len(MODELS)
    for _,g in df[df.status=="fill"].groupby("model"):
        assert (g.entry_ms.to_numpy()[1:]>g.exit_end_ms.to_numpy()[:-1]).all()
    return dict(decisions=grid,trades=df,legs=pd.DataFrame(parts),moves=pd.DataFrame(updates))


def run(out):
    if out.exists():
        raise FileExistsError(out)
    inputs_ok()
    groups = []
    for venue in ("bn","okx"):
        tables = evaluate(venue,*load(venue))
        groups.append(tables)
        print(venue,len(tables["decisions"]),"decisions",flush=True)
    out.mkdir(parents=True)
    for name in groups[0]:
        result = pd.concat([g[name] for g in groups],ignore_index=True)
        export(result,out/(name+".csv.gz"))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--output",type=Path,required=True)
    run(cli.parse_args().output)
