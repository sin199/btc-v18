"""Independent R9 decision, pairing and execution audit from the frozen R6 tapes."""
from argparse import ArgumentParser
from math import fsum, isclose, isfinite, nan
from pathlib import Path
from statistics import median
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT/"v21-consensus"
sys.path[:0] = [str(OLD), str(ROOT/"v21-protect")]
from market6 import DAY, SLOT, STEP, PERIODS, VENUES, inputs, read, venue_data
from audit6 import _trend, _amounts
from audit7 import _atr

HOUR = 12*STEP
EPS = 1e-8
CASH = ("gross","net","funding","funded","stress_funded")
META = ("window","side","episode","age","prior","chosen","phase")
RULES = ("base","delay","fail","protect","both")
LEDGER = ("period","shift","t","venue","rule")
PAIRS = ("period","shift","window","side","t","control_t")


def _tilt(t,slots):
    # Both clocks use the latest 93 slots strictly before T.
    last = ((t-1)//SLOT)*SLOT
    rates = [slots[last-k*SLOT][0] for k in range(93)]
    assert all(map(isfinite,rates)),t
    spread = 10000*(median(rates[3:])-fsum(rates[:3])/3)
    return 1 if spread>1e-10 else -1 if spread < -1e-10 else 0


def _verify_grid(frame,data,period,shift):
    start,end = PERIODS[period]
    offset = shift*HOUR
    np.testing.assert_array_equal(frame.t,np.arange(start+offset,end-SLOT+1,SLOT))
    side = frame.bn_trend.where(frame.bn_trend==frame.by_trend,0)
    chosen = side.ne(0)
    vol = np.zeros(len(frame))
    breaking,following = side.ne(0),side.ne(0)
    for venue in VENUES:
        bars,slots = data[venue]
        _trend(bars,frame,venue)
        atr = _atr(bars).loc[frame.t].to_numpy()
        np.testing.assert_allclose(frame[venue+"_atr"],atr,rtol=0,atol=EPS)
        tilt = np.array([_tilt(t,slots) for t in frame.t])
        np.testing.assert_array_equal(frame[venue+"_tilt"],tilt)
        chosen &= tilt==side

        # Previous completed four-hour interval [T-8h,T-4h) and both closes.
        idx = bars.t.to_numpy().searchsorted(frame.t)
        assert np.all(idx%48==0) and idx[0]>=96
        previous = idx//48-2
        high = bars.h.to_numpy().reshape(-1,48).max(axis=1)[previous]
        low = bars.l.to_numpy().reshape(-1,48).min(axis=1)[previous]
        c = bars.c.to_numpy()
        vol += atr/c[idx-1]/2
        breaking &= side*(c[idx-1]-np.where(side>0,high,low))>0
        following &= side*(c[idx-1]-c[idx-49])>0

    phase = np.select([breaking,following,side.ne(0)],["break","follow","pullback"],"neutral")
    window = np.where((frame.t-offset)%DAY==0,"midnight","open")
    runs = side.ne(side.shift()).cumsum()
    episode = frame.t.groupby(runs).transform("first").where(side.ne(0),-1)
    age = (1+frame.groupby(runs).cumcount()).where(side.ne(0),0)
    prior = chosen.astype(int).groupby([runs,window]).cumsum()-chosen.astype(int)
    for field,want in dict(side=side,chosen=chosen,episode=episode,age=age,prior=prior,
                           window=window,phase=phase).items():
        np.testing.assert_array_equal(frame[field],want,err_msg=f"{period} {shift} {field}")
    adx = (frame.bn_adx14+frame.by_adx14)/2
    np.testing.assert_allclose(frame.vol,vol,atol=1e-12,rtol=0)
    np.testing.assert_allclose(frame.adx,adx,atol=EPS,rtol=0)
    assert np.all(vol>0)
    return frame.assign(vol=vol,adx=adx).loc[side.ne(0)]


def _index(frame,keys):
    assert not frame.duplicated(list(keys)).any(),keys
    return {tuple(getattr(r,k) for k in keys):r for r in frame.itertuples()}


def _pairs(events,lookup):
    """Enumerate the eligible cross product without reading prices or returns."""
    pool = events.loc[events.prior>0]
    for _,part in pool.groupby(["window","side",pool.t%DAY]):
        controls = list(part[~part.chosen].itertuples())
        for r in part[part.chosen].itertuples():
            eligible = []
            for c in controls:
                if r.episode==c.episode:
                    continue
                age = max(r.age,c.age)/min(r.age,c.age)
                vol = max(r.vol,c.vol)/min(r.vol,c.vol)
                adx = abs(r.adx-c.adx)
                if age<=1.5 and vol<=1.5 and adx<=7.5:
                    eligible.append((c.t,age,vol,adx))
            for control,age,vol,adx in eligible:
                key = (r.period,r.shift,r.window,r.side,r.t,control)
                assert key in lookup,("missing pair",key)
                actual = lookup.pop(key)
                np.testing.assert_allclose(
                    [actual.age_ratio,actual.vol_ratio,actual.adx_diff,actual.weight],
                    [age,vol,adx,1/len(eligible)],rtol=0,atol=1e-10,err_msg=str(key))


def _orders(path,s,atr):
    """Evaluate only the close ending at T+4h, using tradable closes since entry."""
    assert path.shape==(96,3) and s in (-1,1) and atr>0
    o,c,v = path.T
    fail = protect = False
    if v[47]>0:
        moves = s*(c[1:48][v[1:48]>0]-o[1])
        best,last = moves.max(),moves[-1]
        fail = last<=-atr+EPS
        protect = best>=atr-EPS and last<=best/2+EPS
    why = "fail" if fail else "protect" if protect else "expiry"
    return dict(base=(1,95,"expiry"),delay=(2,95,"expiry"),
                fail=(1,49,"fail") if fail else (1,95,"expiry"),
                protect=(1,49,"protect") if protect else (1,95,"expiry"),
                both=(1,95 if why=="expiry" else 49,why))


def _value(order,t,path,s,slots):
    i,j,why = order
    out = dict(entry_i=i,exit_i=j,reason=why)
    o,c,v = path.T
    if v[i]<=0 or v[j]<=0:
        return dict(out,status="missing",entry=nan,exit=nan,**dict.fromkeys(CASH,nan))
    x,y = o[i],c[j] if why=="expiry" else o[j]
    assert 0<x<np.inf and 0<y<np.inf
    start = t+i*STEP
    end = t+(j+int(why=="expiry"))*STEP
    payment = 0.
    # The shifted clock crosses a funding slot before even the earliest exit.
    for due in range((start//SLOT+1)*SLOT,end+1,SLOT):
        rate,mark,source = slots[due]
        assert isfinite(rate) and 0<mark<np.inf and source!="missing"
        payment += rate*mark
    amounts = _amounts(x,y,s,payment)
    return dict(out,status="fill",entry=x,exit=y,**{k:amounts[k] for k in CASH})


def _ledger(events,data,lookup):
    for venue in VENUES:
        bars,slots = data[venue]
        times = bars.t.to_numpy()
        tape = bars[["o","c","v"]].to_numpy(dtype=float)
        atr = _atr(bars)
        for r in events.itertuples():
            a = int(times.searchsorted(r.t))
            assert times[a]==r.t and times[a+95]+STEP==r.t+SLOT
            path = tape[a:a+96]
            tickets = _orders(path,r.side,atr.at[r.t])
            for rule in RULES:
                key = (r.period,r.shift,r.t,venue,rule)
                assert key in lookup,("missing order",key)
                row = lookup.pop(key)
                expect = _value(tickets[rule],r.t,path,r.side,slots)
                expect.update({field:getattr(r,field) for field in META})
                for field,want in expect.items():
                    got = getattr(row,field)
                    if field in ("entry","exit",*CASH):
                        ok = np.isnan(got) if np.isnan(want) else isclose(want,got,rel_tol=0,abs_tol=EPS)
                    else:
                        ok = got==want
                    assert ok,(key,field,got,want)


def audit(directory):
    if not __debug__:
        raise RuntimeError("Keep assertions enabled")
    inputs()
    subprocess.run(["sha256sum","--quiet","-c","SHA256SUMS"],cwd=OLD,check=True)
    grid = read(directory/"grid.csv.gz")
    assert grid.chosen.dtype==bool and not grid.duplicated(["period","shift","t"]).any()
    groups = {(p,k):f for (p,k),f in grid.groupby(["period","shift"],dropna=False)}
    assert set(groups)=={(p,k) for p in PERIODS for k in (0,4)}
    markets = {p:venue_data(p) for p in PERIODS}
    verified = {(p,k):_verify_grid(f,markets[p],p,k) for (p,k),f in groups.items()}

    pairs = _index(read(directory/"pairs.csv"),PAIRS)
    count = len(pairs)
    for events in verified.values():
        _pairs(events,pairs)
    assert not pairs,("unexpected pairs",list(pairs)[:5])

    ledger = read(directory/"ledger.csv.gz")
    assert ledger.chosen.dtype==bool
    orders = _index(ledger,LEDGER)
    for (p,_),events in verified.items():
        _ledger(events,markets[p],orders)
    assert not orders,("unexpected orders",list(orders)[:5])
    print(f"Verified {len(grid)} decisions, {count} pairs and {len(ledger)} ledger rows")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("directory",type=Path)
    audit(cli.parse_args().directory)
