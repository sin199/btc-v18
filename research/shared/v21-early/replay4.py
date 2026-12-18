"""Replay the pre-specified signals against the same clock with eight execution rules."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd

import runner
from clock4 import choose, classify, decide
from market import EARLY, CROSS, HISTORY, END, STEP, SLOT, load, read, inputs_ok, tick
from replay import account, export
from entry import confirm
from risk_exit import simulate as half

HERE = Path(__file__).resolve().parent
OLD = HERE.parent/"v21-team"
ORIGIN = 1568505600000
START = 1572566400000
MODELS = ("Early","GateRun","Team","Delay","Hold","Stop","Late","Half")
SESSIONS = ("fresh","bn","okx")


def validate_inputs():
    inputs_ok()
    subprocess.run(["sha256sum","--quiet","-c","INPUTS.sha256"],cwd=HERE,check=True)


def dataset(name):
    if name!="fresh":
        return load(name)
    with np.load(HERE/"inputs/early.npz") as x, np.load(OLD/"inputs/early.npz") as y:
        bars = pd.DataFrame(np.vstack((x["ohlcv"],y["ohlcv"][:60*288])),columns=list("ohlcv"))
    bars.insert(0,"t",np.arange(ORIGIN,EARLY,STEP))
    assert np.isfinite(bars.to_numpy()).all() and bars.v.ge(0).all()
    assert ((bars.l>0)&(bars.l<=np.minimum(bars.o,bars.c))&(bars.h>=np.maximum(bars.o,bars.c))).all()
    amounts = bars[list("ohlc")].to_numpy()*100
    np.testing.assert_allclose(amounts,amounts.round(),atol=1e-6,rtol=0)
    rates = read(HERE/"inputs/funding.csv")
    np.testing.assert_array_equal(rates.t,np.arange(START,EARLY+SLOT,SLOT))
    assert np.isfinite(rates.rate).all()
    slots = {}
    for r in rates.itertuples():
        if np.isfinite(r.mark):
            slots[r.t] = (r.rate,r.mark,"reported")
        else:
            slots[r.t] = (r.rate,bars.c.iat[(r.t-ORIGIN)//STEP-1],"perp_close")
    return bars,slots


def decisions(name,bars):
    begin,limit = {"fresh":(START,EARLY),"bn":(EARLY,END),"okx":(CROSS,END)}[name]
    states = classify(bars)
    dt = states.join(decide(bars,states)).reset_index()
    dt["venue"] = "okx" if name=="okx" else "bn"
    dt["t"] = bars.t.to_numpy()[dt.i]+STEP
    dt["close"] = bars.c.to_numpy()[dt.i]
    dt = dt[(dt.t>=begin)&(dt.t<limit)].reset_index(drop=True)
    np.testing.assert_array_equal(dt.t,np.arange(begin,limit,48*STEP))
    assert "warmup" not in set(dt.regime)
    dt["period"] = (np.where(dt.t<HISTORY,"early","history") if name=="bn" else
                    "fresh" if name=="fresh" else "transfer")
    # Freeze selections before consulting any T+ candles for the two waiting controls.
    picks = [choose(bars,r.i,r.side,r.regime) for r in dt.itertuples()]
    dt["selected"],dt["selection_reason"] = zip(*picks)
    assert (dt.selected.eq(0)|dt.selected.eq(dt.side)).all()
    controls = [confirm(bars,r.i,r.side,r.regime) if r.side else (None,"filtered")
                for r in dt.itertuples()]
    dt["j"] = pd.array([v[0] for v in controls],dtype="Int64")
    dt["entry_reason"] = [v[1] for v in controls]
    dt["confirmed_ms"] = dt.t+(dt.j-dt.i)*STEP
    assert not set(dt.entry_reason).intersection(["warmup","bad_data","pending"])
    return dt


def passive(bars,i,start,side,unit,stop_only):
    end = i+48
    fields = dict(moves=[],legs=[])
    if stop_only:
        o,h,l,c,v = (bars[k].to_numpy() for k in "ohlcv")
        scale = round(1/unit)
        dist = runner._risk(h,l,c,i,scale)
        stop = (round(o[start]*scale)-side*dist)/scale
        fields.update(initial=stop,distance=dist/scale)
        for j in range(start,end+1):
            if v[j]<=0:
                continue
            gap = side*(o[j]-stop)<=0
            if gap or (l[j]<=stop if side==1 else h[j]>=stop):
                fields["legs"].append(dict(j=j,price=o[j] if gap else stop,weight=1.,
                                           reason="initial",at="open" if gap else "intrabar"))
                return fields
    if bars.v.iat[end]<=0:
        raise ValueError("untradable_expiry")
    fields["legs"].append(dict(j=end,price=bars.c.iat[end],weight=1.,reason="expiry",at="close"))
    return fields


def evaluate(name,bars,slots):
    grid = decisions(name,bars)
    book,legs,moves = [],[],[]
    for r in grid.itertuples():
        unit = tick(r.venue,r.t)
        for model in MODELS:
            base = dict(venue=r.venue,i=r.i,t=r.t,model=model,period=r.period)
            side = r.side if model in ("GateRun","Team") else r.selected
            wait = model in ("Team","Late")
            row = dict(**base,regime=r.regime,side=side,raw_side=r.raw_side,gate_side=r.side,
                       selected=r.selected)
            book.append(row)
            if not side:
                row.update(status="skip",reason=r.selection_reason if r.side else r.gate_reason)
                continue
            if wait and pd.isna(r.j):
                row.update(status="skip",reason=r.entry_reason)
                continue
            start = (int(r.j) if wait else r.i)+2+int(model=="Delay")
            row["start"] = start
            try:
                if bars.v.iat[start]<=0:
                    raise ValueError("untradable_entry")
                if model in ("Stop","Hold"):
                    path = passive(bars,r.i,start,side,unit,model=="Stop")
                else:
                    simulate = half if model in ("Half","Team") else runner.simulate
                    path = simulate(bars,r.i,start,side,r.regime,unit)
            except ValueError as err:
                if str(err) not in ("untradable_entry","untradable_expiry"):
                    raise
                row.update(status="missing",reason=str(err))
                continue
            fill,parts = account(bars,slots,base,side,start,path)
            row.update(fill)
            legs.extend(parts)
            moves.extend(dict(**base,**item) for item in path["moves"])
    trades = pd.DataFrame(book)
    assert not trades.duplicated(["venue","t","model"]).any()
    for _,g in trades[trades.status=="fill"].groupby("model"):
        assert (g.entry_ms.to_numpy()[1:]>g.exit_end_ms.to_numpy()[:-1]).all()
    return dict(decisions=grid,trades=trades,legs=pd.DataFrame(legs),moves=pd.DataFrame(moves))


def run(out):
    if out.exists():
        raise FileExistsError(out)
    validate_inputs()
    groups = []
    for name in SESSIONS:
        groups.append(evaluate(name,*dataset(name)))
        print(name,len(groups[-1]["decisions"]),"decisions",flush=True)
    out.mkdir(parents=True)
    for key in groups[0]:
        export(pd.concat([g[key] for g in groups],ignore_index=True),out/(key+".csv.gz"))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--output",type=Path,required=True)
    run(cli.parse_args().output)
