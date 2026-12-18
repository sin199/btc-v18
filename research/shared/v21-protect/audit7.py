"""Independent V21 R7 leg and cash audit, using only R6 sources and five-minute quotes."""
from argparse import ArgumentParser
from math import fsum, isclose, isfinite
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

OLD = Path(__file__).resolve().parent.parent/"v21-consensus"
sys.path.insert(0,str(OLD))
from market6 import PERIODS, SLOT, STEP, VENUES, inputs, read, venue_data

RULES = ("hold","fixed50","fixed100","fixed200","struct","atr_stop","lock","trail","half")
DELAY = (5,10)
KEY = ["period","venue","t","delay","rule"]
EPS = 1e-8


def _atr(bars):
    """Hourly UTC TR, omitting the first hour and seeding Wilder from 14 observations."""
    hr = 12*STEP
    grouped = bars.groupby(bars.t//hr)
    assert grouped.size().eq(12).all()
    high,low,prior = grouped.h.max(),grouped.l.min(),grouped.c.last().shift()
    tr = pd.concat([high-low,(high-prior).abs(),(low-prior).abs()],axis=1).max(axis=1)
    seeded = tr.iloc[14:].copy()
    seeded.iat[0] = fsum(tr.iloc[1:15])/14
    seeded.index = (seeded.index+1)*hr
    return seeded.ewm(alpha=1/14,adjust=False).mean()


def _distance(rule,side,x,low4,high4,atr):
    if rule=="hold":
        return 0.,False
    if rule.startswith("fixed"):
        return x*int(rule[5:])/10000,False
    if rule=="struct":
        width = (x-low4 if side==1 else high4-x)+atr/4
        if width>0:
            return width,False
    return 2*atr,rule=="struct"


def _legs(path,side,rule,width):
    """First crossing of a lagged barrier array. No streaming state from the simulator."""
    o,h,l,c,v = path.T
    n = len(path)
    assert v[0]>0 and v[-1]>0 and side in (-1,1)
    if rule=="hold":
        return [(n-1,1.,c[-1],"expiry")]
    assert width>0
    x = o[0]
    active = v>0
    level = np.full(n,x-side*width,dtype=float)
    half = n
    if rule in ("lock","trail","half"):
        # Close j is not observable until just before the next bar's open.
        qualified = np.flatnonzero(active & (side*(c-x)>=width-EPS))
        if len(qualified):
            effective = int(qualified[0])+1
            if rule=="lock":
                level[effective:] = x
            elif effective<n:
                if side==1:
                    peak = np.maximum.accumulate(np.where(active,c,-np.inf))
                else:
                    peak = np.minimum.accumulate(np.where(active,c,np.inf))
                level[effective:] = peak[effective-1:-1]-side*width
                if rule=="half" and active[effective]:
                    half = effective

    hits = np.flatnonzero(active & ((l<=level+EPS) if side==1 else (h>=level-EPS)))
    if len(hits):
        j = int(hits[0])
        opening_stop = side*(o[j]-level[j])<=EPS
        gap = side*(o[j]-level[j]) < -EPS
        price,reason = (o[j],"gap") if gap else (level[j],"stop")
    else:
        j,opening_stop,price,reason = n-1,False,c[-1],"expiry"
    # At the same index an opening stop wins, but a later wick follows the reduction.
    if half<j or (half==j and not opening_stop):
        return [(half,.5,o[half],"half"),(j,.5,price,reason)]
    return [(j,1.,price,reason)]


def _cash(legs,x,s,slot):
    """Expanded round-trip costs, weighting both opening and closing notionals per leg."""
    rate,mark,source = slot
    assert isfinite(rate) and 0<mark<np.inf and source!="missing"
    gross = fsum(q*s*10000*(y-x)/x for _,q,y,_ in legs)
    def net(fee,slip):
        return fsum(q*(s*10000*(y-x)/x*(1+fee*slip/1e8)-(fee+slip)*(1+y/x))
                    for _,q,y,_ in legs)
    held = fsum(q for _,q,_,why in legs if why=="expiry")
    funding = -s*held*rate*mark*10000/x
    base = net(5,2)
    # Incremental loss from a 10 bp worse stop fill, including its fee and slip.
    stopped = fsum(q*y/x for _,q,y,why in legs if why in ("gap","stop"))
    extra = 10*stopped*(1-s*.0002)*(1-s*.0005)
    return dict(gross=gross,net=base,funding=funding,funded=base+funding,
                stress_funded=net(10,5)+funding,adverse_funded=base+funding-extra)


def _compare(row,expected,key):
    for field,want in expected.items():
        got = getattr(row,field)
        if field in ("entry","atr","low4","high4","dist","first_price","last_price",
                     "gross","net","funding","funded","stress_funded","adverse_funded"):
            assert isclose(got,want,abs_tol=1e-7,rel_tol=0),(key,field,got,want)
        else:
            assert got==want,(key,field,got,want)


def _venue(bars,slots,source,lookup):
    atr = _atr(bars)
    t = bars.t.to_numpy()
    raw = bars[list("ohlcv")].to_numpy(dtype=float)
    count = 0
    for ref in source.itertuples():
        a,b = t.searchsorted([ref.t,ref.t+SLOT])
        assert t[a]==ref.t and t[b-1]+STEP==ref.t+SLOT and b-a==96
        assert ref.side==ref.consensus and ref.side in (-1,1) and ref.hours==8
        assert ref.entry_ms==ref.t+STEP and ref.exit_ms==ref.t+SLOT
        assert ref.entry==raw[a+1,0] and ref.exit==raw[b-1,3]
        low4,high4 = raw[a-48:a,2].min(),raw[a-48:a,1].max()
        unit = atr.at[ref.t]
        for delay in DELAY:
            path = raw[a+delay//5:b]
            x = path[0,0]
            for rule in RULES:
                key = (ref.period,ref.venue,ref.t,delay,rule)
                assert key in lookup,("missing",key)
                row = lookup.pop(key)
                width,fallback = _distance(rule,ref.side,x,low4,high4,unit)
                legs = _legs(path,ref.side,rule,width)
                j,q,y,cause = legs[0]
                k,_,z,end = legs[-1]
                amounts = _cash(legs,x,ref.side,slots[ref.t+SLOT])
                _compare(row,dict(side=ref.side,entry=x,atr=unit,low4=low4,high4=high4,
                    dist=width,fallback=fallback,first_i=j,first_qty=q,first_price=y,first_reason=cause,
                    last_i=k,last_price=z,last_reason=end,**amounts),key)
                if rule=="hold":
                    if delay==5:
                        _compare(ref,{k:amounts[k] for k in ("gross","net","funding","funded","stress_funded")},key)
                    else:
                        _compare(row,dict(funded=ref.delay_funded),key)
                count += len(legs)
    return count


def audit(path):
    if not __debug__:
        raise RuntimeError("Enable assertions")
    inputs()
    subprocess.run(["sha256sum","--quiet","-c","SHA256SUMS"],cwd=OLD,check=True)
    frozen = read(OLD/"results/trades.csv.gz")
    src = frozen.query("group=='agree' and window=='open'")
    assert src.status.eq("fill").all() and src.delay_status.eq("fill").all()
    assert not src.duplicated(["period","venue","t"]).any()
    book = read(path)
    assert len(book)==len(src)*len(DELAY)*len(RULES) and not book.duplicated(KEY).any()
    lookup = {tuple(getattr(r,k) for k in KEY):r for r in book.itertuples()}
    legs = 0
    for period in PERIODS:
        data = venue_data(period)
        for venue in VENUES:
            source = src[(src.period==period)&(src.venue==venue)]
            assert len(source)=={"main":195,"early":18}[period],(period,venue)
            legs += _venue(*data[venue],source,lookup)
    assert not lookup
    print(f"Verified {len(src)} source entries, {len(book)} executions and {legs} legs")


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("trades",type=Path)
    audit(parser.parse_args().trades)
