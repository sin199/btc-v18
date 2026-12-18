"""Cross-language check of V16 and independent arithmetic for the V21 comparisons."""
import argparse
import json
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd

from engine import F,D,H,HERE,tape


def original(origin,start,raw,spot):
    payload = raw.astype("<f8").tobytes()+spot.astype("<f8").tobytes()
    return json.loads(subprocess.check_output(["node",str(HERE/"reference.cjs"),
                      str(origin),str(start),str(len(raw))],input=payload))


def check_signals(model,group,moves,archive):
    archived = pd.DataFrame(archive["events"])
    x = group[group.model==model]
    for key in ("t","end","s","days","price","initial","stop"):
        np.testing.assert_allclose(x[key],archived[key],atol=1e-8,rtol=0)
    labels = {"15 分钟收盘触及跟踪线":"stop","4 小时 ADX 低于 20":"weak",
              "4 小时收盘穿越 EMA20":"ema","观察到期":"due"}
    np.testing.assert_array_equal(x.out,archived.out.map(labels))
    np.testing.assert_array_equal(x.trigger,archived.trigger.map(
        lambda t:"break" if "8" in t else "retest"))
    path = moves[moves.model==model][["t","at","stop","peak"]]
    np.testing.assert_allclose(path,archive["updates"],atol=1e-8,rtol=0)
    return dict(model=model,events=len(x),moves=len(path))


def short(r,o,raw):
    i = (r.t-o)//F-1
    assert r.entry_ms==r.t+F and r.entry==raw[i+2,0]
    assert (raw[i+2:i+13,4]>0).all()
    if r.method!="Hold":
        scale = 100 if r.t<1651363200000 else 10
        unit = np.rint(raw[i-14:i+1,:4]*scale).astype(int)
        tr = np.max([unit[1:,1]-unit[1:,2],abs(unit[1:,1]-unit[:-1,3]),
                    abs(unit[1:,2]-unit[:-1,3])],axis=0)
        dist = int(np.ceil(max(3*sum(tr)/28,3*unit[-1,3]/1000)))
        entry = round(r.entry*scale)
        limit = entry-r.s*dist
        peak = entry
        # Independently find the first tick that covers fees and slippage.
        def paid(y):
            return r.s*(y-entry)*10000-7*(entry+y)+r.s*(y-entry)*.001
        be = entry+int(14*entry/10000)*r.s
        while paid(be)<0:
            be += r.s
        while paid(be-r.s)>=0:
            be -= r.s
        why = "initial"
        for j in range(i+2,i+13):
            a,h,l,_ = np.rint(raw[j,:4]*scale).astype(int)
            if r.s*(l-limit if r.s>0 else h-limit)<=0:
                crossed = r.s*(a-limit)<=0
                assert r.exit_ms==o+j*F and r.width_min==(0 if crossed else 5)
                assert r.reason==why and round(r.exit_price*scale)==(a if crossed else limit)
                return
            peak = max(peak,h) if r.s==1 else min(peak,l)
            gain = r.s*(peak-entry)
            if r.method=="Runner" and gain>=dist:
                tight = gain>=2*dist
                trail = peak-r.s*((dist+1)//2 if tight else dist)
                new = max(trail,be) if r.s==1 else min(trail,be)
                if r.s*(new-limit)>0:
                    limit = new
                    why = "profit" if tight else ("breakeven" if limit==be else "trail")
    assert r.exit_price==raw[i+12,3] and r.exit_ms==r.t+12*F and r.reason=="expiry"


def check_cost(trades,signals,anchor,o,raw):
    if anchor:
        base = HERE/"../../codex-b"
        fees = pd.read_csv(base/"data/bn-funding.csv")
        last = pd.read_csv(base/"versions/last-funding.csv").query('venue=="bn"')
        fees = pd.concat([fees,last])
        fees["t"] = (fees.ts_ms/(8*H)).round().astype(int)*(8*H)
    else:
        fees = pd.read_csv(HERE/"inputs/funding.csv")
    lookup = {r.t:r for r in fees.itertuples()}
    for method,part in trades.groupby("method"):
        model = "NoFlow" if method=="NoFlow" else "Trend"
        sig = signals[signals.model==model]
        np.testing.assert_array_equal(sig[["t","s"]],part[["t","s"]])
        for r,a in zip(part.itertuples(),sig.itertuples()):
            if method in ("Trend","Delay","NoFlow"):
                lag = 2*F if method=="Delay" else F
                assert r.entry_ms==a.t+lag and r.exit_ms==a.end+lag
                assert r.entry==raw[(a.t+lag-o)//F,0] and r.exit_price==raw[(a.end+lag-o)//F,0]
                assert r.reason==a.out
            else:
                short(r,o,raw)
            payment = 0.
            for k in range((r.entry_ms//(8*H)+1)*8*H,r.exit_ms+1,8*H):
                row = lookup[k]
                price = raw[(k-o)//F-1,3] if np.isnan(row.mark) else row.mark
                payment -= r.s*row.rate*price/r.entry*10000
            ratio = r.exit_price/r.entry
            gross = r.s*(ratio-1)*10000
            for fee,slip,y in [(5,2,r.funded),(10,5,r.stress)]:
                net = gross-(1+ratio)*(fee+slip)+r.s*(ratio-1)*fee*slip/10000
                assert abs(net+payment-y)<1e-7 and abs(payment-r.funding)<1e-7


def check_intervals(rows,tests):
    table = rows.pivot(index="t",columns="method",values="funded").dropna(subset=["Trend"])
    start = int(pd.Timestamp("2022-01-01",tz="UTC").timestamp()*1000)
    count = (1765843200000-start)//D
    sample = (table.index-start)//D
    rng = np.random.default_rng(2102)
    starts = rng.integers(count,size=(10000,(count+29)//30))
    values = table[["Trend","Hold"]].to_numpy()
    values[:,1] = values[:,0]-values[:,1]
    draws = []
    for row in starts:
        repeated = ((row[:,None]+np.arange(30))%count).ravel()[:count]
        weights = np.bincount(repeated,minlength=count)[sample]
        draws.append(np.average(values,axis=0,weights=weights))
    np.testing.assert_allclose(values.mean(axis=0),tests.estimate,atol=1e-8)
    np.testing.assert_allclose(np.quantile(draws,[.0125,.9875],axis=0).T,
                               tests[["lo","hi"]],atol=1e-8)


def verify(folder,out):
    if out.exists() or not __debug__:
        raise ValueError("Choose a fresh output file and enable assertions")
    keys = ("signals","stops","trades")
    tables = [pd.read_csv(folder/(k+".csv")) for k in keys]
    checks = []
    for anchor,label in [(True,"reference"),(False,"history")]:
        o,start,raw,spot = tape(anchor)
        ref = original(o,start,raw,spot)
        x,m,b = [df[df["sample"]==label] for df in tables]
        for model,archive in ref.items():
            counts = check_signals(model,x,m,archive)
            checks.append(dict(sample=label,**counts,executions=int(((b.method=="NoFlow")==
                                (model=="NoFlow")).sum())))
        check_cost(b,x,anchor,o,raw)
        if not anchor:
            check_intervals(b,pd.read_csv(folder/"tests.csv"))
    print(pd.DataFrame(checks).to_string(index=False))
    pd.DataFrame(checks).to_csv(out,index=False,mode="x")


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,default=HERE/"results")
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    verify(args.results,args.output)
