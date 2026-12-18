"""Reconstruct every R8 clock, confirmation and cash flow using pre-R8 sources."""
from argparse import ArgumentParser
from math import isclose, isfinite, nan
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT/"v21-consensus"
sys.path[:0] = [str(OLD), str(ROOT/"v21-protect")]
from market6 import DAY, PERIODS, SLOT, STEP, VENUES, inputs, read, venue_data
from audit6 import _signals, _trend, _amounts
from audit7 import _atr

KEY = ["period","venue","t","rule"]
CASH = ("gross","net","funding","funded","stress_funded")
EPS = 1e-8


def _events(grid):
    """Build episodes on the entire R6 clock before filtering neutral rows."""
    direction = grid.bn_trend.where(grid.bn_trend==grid.by_trend,0)
    starts = grid.t.where(direction.ne(direction.shift())).ffill().astype("int64")
    selected = (direction!=0)&(direction==grid.bn_tilt)&(direction==grid.by_tilt)
    np.testing.assert_array_equal(selected,grid.group.eq("agree"))
    np.testing.assert_array_equal(direction.where(selected,0),grid.consensus)
    adx = (grid.bn_adx14+grid.by_adx14)/2
    enriched = grid.assign(direction=direction,chosen=selected,episode=starts,
        age=1+(grid.t-starts)//SLOT,adx=adx,band=np.searchsorted([35.,45.],adx,side="right"),
        window=np.where(grid.t%DAY==0,"midnight","open"))
    return enriched.loc[direction!=0]


def _previous(mask):
    """An observation can arm a confirmation only on a strictly later bar."""
    return np.r_[False,np.logical_or.accumulate(mask[:-1])]


def _tickets(path,prior,atr,s,chosen):
    """Map rule to entry signal/fill indices, exit signal/fill indices and reason."""
    tickets = {"base":(-1,1,-1,95,"expiry"), "delay":(-1,2,-1,95,"expiry")}
    if not chosen:
        return tickets
    assert atr>0 and isfinite(atr) and s in (-1,1)
    o,h,l,c,v = path.T
    top,bottom,ref = prior[:,1].max(),prior[:,2].min(),prior[-1,3]
    active = v>0
    first_hour = active[:12] & (prior[-1,4]>0)
    change = s*(c[:12]-ref)
    pull = _previous(first_hour & (change <= -atr/2+EPS)) & (change>=-EPS)
    breakout = (c[:12]>top+EPS) if s==1 else (c[:12]<bottom-EPS)
    for name,confirmation in (("pull",pull),("break",breakout)):
        hits = np.flatnonzero(first_hour & confirmation)
        if len(hits):
            j = int(hits[0])
            tickets[name] = (j,j+2,-1,95,"expiry")
        else:
            tickets[name] = (-1,-1,-1,-1,"skip")

    # Only closes at indices 1..93 can execute before the settlement time.
    held = active.copy()
    held[0] = False
    held[94:] = False
    invalid = held & ((c<bottom-EPS) if s==1 else (c>top+EPS))
    armed = _previous(held & (s*(c-o[1])>=atr-EPS))
    # Each window preceding j=4..93 covers bars j-3,j-2,j-1, excluding j.
    def triples(x):
        return np.lib.stride_tricks.sliding_window_view(x[1:93],3)

    if s==1:
        crossing = c[4:94]<triples(l).min(axis=1)-EPS
    else:
        crossing = c[4:94]>triples(h).max(axis=1)+EPS
    reversal = held & armed
    reversal[:4] = False
    reversal[4:94] &= triples(active).all(axis=1) & crossing
    for name,trigger in (("invalid",invalid),("reversal",reversal),("both",invalid|reversal)):
        hits = np.flatnonzero(trigger)
        if len(hits):
            j = int(hits[0])
            why = "invalid" if name!="reversal" and invalid[j] else "reversal"
            tickets[name] = (-1,1,j,j+2,why)
        else:
            tickets[name] = tickets["base"]
    return tickets


def _value(ticket,path,s,slot):
    a,i,b,j,why = ticket
    result = dict(entry_signal=a,entry_i=i,exit_signal=b,exit_i=j,reason=why)
    if why=="skip":
        return dict(result,status="skip",entry=nan,exit=nan,**dict.fromkeys(CASH,0.))
    if path[i,4]<=0 or path[j,4]<=0:
        return dict(result,status="missing",entry=nan,exit=nan,**dict.fromkeys(CASH,nan))
    x = path[i,0]
    y = path[j,3] if why=="expiry" else path[j,0]
    assert 0<x<np.inf and 0<y<np.inf
    payment = 0.
    if why=="expiry":
        rate,mark,source = slot
        assert isfinite(rate) and 0<mark<np.inf and source!="missing"
        payment = rate*mark
    # R6's independent audit uses the expanded cost equation including fee x slip.
    amounts = _amounts(x,y,s,payment)
    return dict(result,status="fill",entry=x,exit=y,**{k:amounts[k] for k in CASH})


def _compare(key,row,expected):
    for field,want in expected.items():
        got = getattr(row,field)
        if pd.isna(want):
            ok = pd.isna(got)
        elif field in (*CASH,"entry","exit","adx","delay_funded","atr"):
            ok = isclose(got,want,rel_tol=0,abs_tol=EPS)
        else:
            ok = got==want
        assert ok,(key,field,got,want)


def _venue(venue,bars,slots,grid,events,lookup,baseline):
    _trend(bars,grid,venue)
    for r in grid.itertuples():
        _signals(r,slots,venue)
    atr = _atr(bars)
    times = bars.t.to_numpy()
    tape = bars[list("ohlcv")].to_numpy(dtype=float)
    for r in events.itertuples():
        a = int(times.searchsorted(r.t))
        assert a>=48 and times[a]==r.t and times[a+95]+STEP==r.t+SLOT
        prior,path = tape[a-48:a],tape[a:a+96]
        assert prior[-1,3]==getattr(r,venue+"_close")
        meta = dict(side=r.direction,chosen=r.chosen,episode=r.episode,age=r.age,
                    adx=r.adx,band=r.band,window=r.window,atr=atr.at[r.t],close0=prior[-1,3],
                    low4=prior[:,2].min(),high4=prior[:,1].max())
        parent = (r.period,venue,r.t)
        old = baseline[parent]
        assert old.side==r.side and (old.side==r.direction or old.group=="neither")
        tickets = _tickets(path,prior,atr.at[r.t],r.direction,r.chosen)
        for rule,ticket in tickets.items():
            key = (*parent,rule)
            assert key in lookup,("missing key",key)
            values = _value(ticket,path,r.direction,slots[r.t+SLOT])
            _compare(key,lookup.pop(key),dict(meta,**values))
            # R6 skipped neither, so those controls can only be verified from quotes.
            if old.side and rule=="base":
                _compare(key,old,{k:values[k] for k in ("status","entry","exit",*CASH)})
            elif old.status=="fill" and rule=="delay":
                _compare(key,old,dict(delay_status=values["status"],delay_funded=values["funded"]))


def audit(path):
    if not __debug__:
        raise RuntimeError("Keep assertions enabled")
    inputs()
    subprocess.run(["sha256sum","--quiet","-c","SHA256SUMS"],cwd=OLD,check=True)
    frozen = read(OLD/"results/decisions.csv.gz")
    baseline = {(r.period,r.venue,r.t):r for r in read(OLD/"results/trades.csv.gz").itertuples()
                if r.hours==8}
    assert len(baseline)==len(frozen)*len(VENUES)
    book = read(path)
    assert not book.duplicated(KEY).any() and book.chosen.dtype==bool
    lookup = {(r.period,r.venue,r.t,r.rule):r for r in book.itertuples()}
    assert len(lookup)==len(book)
    for period,(start,end) in PERIODS.items():
        grid = frozen.loc[frozen.period==period]
        np.testing.assert_array_equal(grid.t,np.arange(start,end,SLOT))
        events = _events(grid)
        assert (len(events),events.chosen.sum())=={"early":(492,26),"main":(1593,287)}[period]
        data = venue_data(period)
        for venue in VENUES:
            _venue(venue,*data[venue],grid,events,lookup,baseline)
    assert not lookup,("unexpected keys",list(lookup)[:5])
    print(f"Verified {len(book)} ledger rows against R6 inputs and execution clocks")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("ledger",type=Path)
    audit(cli.parse_args().ledger)
