"""Compare T+5 with T+6..8 openings on the fixed V23 calendar."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from assess import HERE, FEES, STRESS, fees_with_funding, load_market
from core import EPS, SYMBOL, stop_price
from labels import outcomes

MIN = 60_000
RULES = {"open_5m": (5,), "open_6_to_8m": (6,7,8)}


def path(bars, t, side, reference, stop, candidates):
    """At each open use only that open and the prior waiting path to admit."""
    entry = opened = target = None
    for row in bars.itertuples(index=False):
        start = int(row.t)-MIN
        minute = (start-t)//MIN
        adverse = row.low if side==1 else row.high
        favorable = row.high if side==1 else row.low
        gap_stop = side*(row.open-stop) <= EPS
        if entry is None:
            if minute > candidates[-1]:
                break
            if gap_stop:
                return "wait_stop", None
            if minute in candidates and abs(row.open-reference) <= reference*.0015+EPS:
                entry, opened = float(row.open), start
                target = entry*(1+side*.0045)
            elif side*(adverse-stop)<=EPS:
                return "wait_stop", None
            else:
                continue
        if gap_stop:
            exit_t, price, why = start, row.open, "open_stop"
        elif side*(row.open-target) >= -EPS:
            exit_t, price, why = start, row.open, "open_target"
        elif side*(adverse-stop) <= EPS:
            exit_t, price, why = row.t, stop, "stop"
        elif side*(favorable-target) >= -EPS:
            exit_t, price, why = row.t, target, "target"
        elif int(row.t) == t+60*MIN:
            exit_t, price, why = row.t, row.close, "expiry"
        else:
            continue
        return "filled", (opened, entry, int(exit_t), float(price), why)
    return "deviation", None


def minute_window(archive, minutes, i):
    t = int(archive.t.iat[i])
    times = np.arange(t+MIN, t+61*MIN, MIN)
    if not np.isin(times,minutes.index).all():
        raise ValueError("Missing confirmed minutes for a fixed alert")
    segment = minutes.loc[times].reset_index(names="t")
    fields = ["open","high","low","close","volume"]
    o,hi,lo,c,v = (segment[f].to_numpy().reshape(12,5) for f in fields)
    aggregate = np.column_stack((o[:,0],hi.max(1),lo.min(1),c[:,4],v.sum(1)))
    ref = archive.iloc[i+1:i+13][fields].to_numpy()
    np.testing.assert_allclose(aggregate,ref,rtol=0,atol=1e-8)
    return segment


def evaluate(venue, data, clock):
    bars, funds, start = load_market(venue, HERE.parent/"joint-target"/"inputs")
    archive_index = bars.reset_index().set_index("t")["index"]
    source = pd.read_csv(data/f"{venue}-minutes.csv.gz",float_precision="round_trip")
    assert source.t.is_unique and source.t.mod(MIN).eq(0).all() and np.isfinite(source).all().all()
    assert (source.low>0).all() and (source.volume>=0).all()
    assert (source.low<=source[["open","close"]].min(axis=1)).all()
    assert (source.high>=source[["open","close"]].max(axis=1)).all()
    minutes = source.set_index("t")
    truth = outcomes(bars)
    stops = {s: stop_price(bars,s).to_numpy() for s in (1,-1)}
    result = []
    for row in clock[clock.venue == venue].itertuples(index=False):
        i = int(archive_index.loc[row.t])
        assert start <= i < len(bars)-12
        t,s = int(row.t),int(row.side)
        x = minute_window(bars,minutes,i)
        base = float(bars.close.iat[i])
        early = bool(truth["direction"][i]==s)
        assert early == row.early
        first25 = np.flatnonzero(s*(bars.close.iloc[i+1:i+13].to_numpy()-base)>=base*.0025-EPS)
        strict = bool(len(first25) and (first25[0]+1)*5-5.25>=10)
        for name, offsets in RULES.items():
            status, trade = path(x,t,s,base,stops[s][i],offsets)
            net = stress = 0.
            opened = entry = exit_t = price = None
            why = "none"
            if trade:
                opened,entry,exit_t,price,why = trade
                leg = [(exit_t,price,1.,why)]
                net,_ = fees_with_funding(entry,leg,s,opened,funds,FEES)
                stress,_ = fees_with_funding(entry,leg,s,opened,funds,STRESS)
            won = why.endswith("target")
            result.append(dict(venue=venue,t=t,side=s,rule=name,status=status,entry_t=opened,entry=entry,
                               exit_t=exit_t,exit_price=price,exit_reason=why,net=net,stress=stress,
                               early=early,target=won,joint=bool(early and won),
                               strict_joint=bool(early and won and strict)))
    return pd.DataFrame(result)


def self_test():
    t = 1800000
    flat = pd.DataFrame(dict(t=t+np.arange(1,61)*MIN,open=10_000.,high=10_005.,low=9995.,close=10_000.))
    for s in (1,-1):
        stop, sample = 10_000-s*30, flat.copy()
        adverse,good = ("low","high") if s==1 else ("high","low")
        sample.loc[5,adverse] = stop
        assert path(sample,t,s,10_000,stop,(6,7,8))[0]=="wait_stop"
        sample = flat.copy()
        for j in (6,7):
            sample.loc[j,["open",good]]=10_000+s*20
        sample.loc[8,good]=10_000+s*45
        status, trade=path(sample,t,s,10_000,stop,(6,7,8))
        assert status=="filled" and trade[0]==t+8*MIN and trade[-1]=="target"
        sample.loc[8,adverse]=stop
        assert path(sample,t,s,10_000,stop,(6,7,8))[1][-1]=="stop"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--minutes",type=Path,default=HERE/"minute-inputs")
    p.add_argument("--output",type=Path,default=HERE/"results")
    args=p.parse_args()
    clock=pd.read_csv(HERE.parent/"joint-target"/"results"/"calls.csv").query("period=='fresh' and model=='V23'")
    detail=pd.concat([evaluate(v,args.minutes,clock) for v in SYMBOL],ignore_index=True)
    stats=detail.groupby(["venue","rule"],sort=False).agg(n=("t","size"),
        filled=("status",lambda s:s.eq("filled").sum()),joint=("joint","sum"),
        strict=("strict_joint","sum"),target=("target","sum"),net=("net","mean"),
        stress=("stress","mean")).reset_index()
    args.output.mkdir(parents=True,exist_ok=True)
    detail.to_csv(args.output/"minute-calls.csv",index=False,float_format="%.8f")
    stats.to_csv(args.output/"minute-summary.csv",index=False,float_format="%.8f")
    print(stats.round(4).to_string(index=False))


if __name__=="__main__":
    self_test()
    main()
