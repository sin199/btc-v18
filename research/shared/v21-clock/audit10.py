"""Rebuild the archived R10 ledger from R6 quotes and the two frozen R9 clocks."""
from argparse import ArgumentParser
from itertools import product
from math import isclose, isfinite, isnan, nan
from pathlib import Path
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT/"v21-repeat"
sys.path[:0] = [str(OLD), str(ROOT/"v21-consensus")]
from audit9 import _verify_grid
from audit6 import _amounts
from market6 import PERIODS, SLOT, STEP, VENUES, inputs, read, venue_data

KEY = ["period","venue","t","side"]
FACTORS = ("trend","fund","memory")
CASH = ("gross","net","funding","funded","stress_funded")
# Elapsed five-minute intervals from T to the entry and exit instants.
CLOCKS = {"early":(1,96),"wait":(49,96),"late":(49,144),"delay":(50,144),"cut":(1,49)}
EPS = 1e-8


def _history(frame):
    """Snapshot a signed memory before applying the current trend or funding."""
    previous = None
    chosen = set()
    for r in frame.itertuples():
        memory = 0
        if previous is not None and (previous.episode,r.window) in chosen:
            memory = previous.side
        yield r,memory
        if r.chosen:
            chosen.add((r.episode,r.window))
        previous = r


def _states(original,later):
    # The last original slot of each period has no matching full 12-hour tape.
    early,late = list(_history(original)),list(_history(later))
    assert len(early)==len(late)+1
    for (a,ma),(b,mb) in zip(early[:-1],late,strict=True):
        assert a.t+SLOT//2==b.t and a.window==b.window and a.period==b.period
        for s in (-1,1):
            if s not in (a.side,b.side):
                continue
            flags = (dict(trend=r.bn_trend==r.by_trend==s,
                          fund=r.bn_tilt==r.by_tilt==s,
                          memory=m==s,prior=r.prior,episode=r.episode,phase=r.phase)
                     for r,m in ((a,ma),(b,mb)))
            state = {k+suffix:v for suffix,f in zip(("0","4"),flags,strict=True)
                     for k,v in f.items()}
            for bits in product("01",repeat=3):
                state["s"+"".join(bits)] = all(state[k+("4" if bit=="1" else "0")]
                                               for k,bit in zip(FACTORS,bits,strict=True))
            assert state["s000"]==(a.side==s and a.chosen and a.prior>0)
            assert state["s111"]==(b.side==s and b.chosen and b.prior>0)
            yield a,s,dict(window=a.window,**state)


def _effects(state,late):
    """Each active coalition contributes a signed weight of 1/3 or 1/6."""
    numerators = dict.fromkeys(FACTORS,0)
    for bits in product((0,1),repeat=3):
        if not state["s"+"".join(map(str,bits))]:
            continue
        if isnan(late):
            return {k+"_effect":nan for k in FACTORS}
        for k,bit in zip(FACTORS,bits,strict=True):
            others = sum(bits)-bit
            numerators[k] += (1 if bit else -1)*(1 if others==1 else 2)
    assert sum(numerators.values())==6*(int(state["s111"])-int(state["s000"]))
    return {k+"_effect":n*late/6 if n else 0. for k,n in numerators.items()}


def _pricing(path,s,atr,slot):
    assert path.shape==(144,3) and s in (-1,1) and atr>0
    o,c,v = path.T
    result = {"peak":bool(v[1]>0 and np.any((v[1:48]>0)&(s*(c[1:48]-o[1])>=atr-EPS)))}
    rate,mark,source = slot
    assert isfinite(rate) and 0<mark<np.inf and source!="missing"
    for name,(start,end) in CLOCKS.items():
        # cut exits on an open. The other clocks use the last close before expiry.
        j = end if name=="cut" else end-1
        if v[start]<=0 or v[j]<=0:
            row = dict(status="missing",entry=nan,exit=nan,**dict.fromkeys(CASH,nan))
        else:
            x,y = o[start],o[j] if name=="cut" else c[j]
            assert 0<x<np.inf and 0<y<np.inf
            due = rate*mark if start*STEP<SLOT<=end*STEP else 0.
            amounts = _amounts(x,y,s,due)
            row = dict(status="fill",entry=x,exit=y,**{k:amounts[k] for k in CASH})
        result.update({name+"_"+k:v for k,v in row.items()})
    return result


def _verify(key,row,expected):
    for name,want in expected.items():
        got = getattr(row,name)
        if isinstance(want,(float,np.floating)):
            ok = isnan(got) if isnan(want) else isclose(got,want,rel_tol=0,abs_tol=EPS)
        else:
            ok = got==want
        assert ok,(key,name,got,want)


def _check_period(period,grid,lookup):
    data = venue_data(period)
    original,later = (grid.loc[grid["shift"]==k] for k in (0,4))
    _verify_grid(original,data,period,0)
    _verify_grid(later,data,period,4)
    states = list(_states(original,later))
    for venue in VENUES:
        bars,slots = data[venue]
        times = bars.t.to_numpy()
        tape = bars[["o","c","v"]].to_numpy(dtype=float)
        for r,s,state in states:
            key = (period,venue,r.t,s)
            assert key in lookup,("missing row",key)
            i = int(times.searchsorted(r.t))
            assert times[i]==r.t and times[i+143]+STEP==r.t+144*STEP
            priced = _pricing(tape[i:i+144],s,getattr(r,venue+"_atr"),slots[r.t+SLOT])
            effects = _effects(state,priced["late_funded"])
            _verify(key,lookup.pop(key),{**state,**priced,**effects})


def audit(directory):
    if not __debug__:
        raise RuntimeError("Keep assertions enabled")
    inputs()
    subprocess.run(["sha256sum","--quiet","-c","SHA256SUMS"],cwd=OLD,check=True)
    grid = read(OLD/"results/grid.csv.gz")
    assert grid.period.isin(PERIODS).all() and grid["shift"].isin([0,4]).all()
    ledger = read(directory/"ledger.csv.gz")
    assert not ledger.duplicated(KEY).any()
    lookup = {(r.period,r.venue,r.t,r.side):r for r in ledger.itertuples()}
    for period in PERIODS:
        _check_period(period,grid[grid.period==period],lookup)
    assert not lookup,("unexpected rows",list(lookup)[:5])
    print(f"Verified {len(ledger)} archived rows, eight selection lists, five clocks and attribution")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("directory",type=Path)
    audit(cli.parse_args().directory)
