"""Verify every V21 clock and leg, test truncation, and reproduce both paired intervals."""
from argparse import ArgumentParser
from collections import defaultdict
from math import isclose,isnan
from pathlib import Path

import numpy as np
import pandas as pd

from market import load, read, HERE, DAY, STEP, SLOT, EARLY, HISTORY, CROSS, END, inputs_ok
from leg_check import check_path
from regime import classify
from direction import decide
from entry import confirm


def same(x,y):
    assert (isnan(x) and isnan(y)) or isclose(x,y,abs_tol=1e-7,rel_tol=1e-10),(x,y)


def signals(bars,grid):
    # Recompute with pandas' seeded exponential windows on closed four-hour candles.
    b = bars.groupby(bars.t//(48*STEP)).agg({"c":"last","h":"max","l":"min"}).reset_index(drop=True)
    def smooth(x,n,alpha):
        z = x.dropna()
        v = z.iloc[n-1:].copy()
        v.iat[0] = z.iloc[:n].mean()
        return v.ewm(alpha=alpha,adjust=False).mean().reindex(b.index)
    fast,mid,slow = [smooth(b.c,n,2/(n+1)) for n in (20,50,200)]
    u,d = b.h.diff(),-b.l.diff()
    plus = smooth(u.where((u>d)&(u>0),0).iloc[1:],14,1/14)
    minus = smooth(d.where((d>u)&(d>0),0).iloc[1:],14,1/14)
    dx = 100*(plus-minus).abs()/(plus+minus)
    adx = smooth(dx,14,1/14)
    tr = np.maximum(b.h,b.c.shift())-np.minimum(b.l,b.c.shift())
    burst = tr>=1.5*tr.shift().rolling(14).mean()
    high = b.h.shift().rolling(6).max()
    low = b.l.shift().rolling(6).min()
    trend = np.select([(b.c>fast)&(fast>mid)&(mid>slow)&(plus>minus)&(adx>25),
                       (b.c<fast)&(fast<mid)&(mid<slow)&(plus<minus)&(adx>25)],[1,-1],0)
    expansion = np.where(burst,np.sign((b.c-high).clip(lower=0)+(b.c-low).clip(upper=0)),0)
    idx = grid.i.to_numpy()//48
    np.testing.assert_array_equal(grid.regime,np.where(expansion,"expansion",np.where(trend,"trend","range"))[idx])
    np.testing.assert_array_equal(grid.bias,np.where(expansion,expansion,trend)[idx])
    np.testing.assert_allclose(grid.adx14,adx.iloc[idx],atol=1e-8)
    o,h,l,c,v = (bars[k].to_numpy() for k in "ohlcv")
    typical = ((b.h-b.l)/b.c).shift().rolling(6).median().to_numpy()
    for r in grid.itertuples():
        i = r.i
        assert i%48==47 and r.t==bars.t.iat[i]+STEP and r.close==c[i]
        prior = slice(i-335,i-47)
        hour = slice(i-11,i+1)
        if not v[i] or not v[hour].sum() or not v[prior].sum():
            assert r.gate_reason=="bad_data" and r.raw_side==r.side==0
            continue
        anchor = np.average(c[prior],weights=v[prior])
        current = np.average(c[hour],weights=v[hour])
        same(anchor,r.dir_anchor)
        same(current,r.dir_hour)
        rev = r.regime=="range"
        s = np.sign(anchor-c[i]) if rev else r.bias
        room = abs(anchor/c[i]-1) if rev else typical[i//48]
        same(room*10000,r.dir_room_bp)
        reason = ("no_side" if s==0 else "low_room" if room<.0028 else
                  "outside_range" if rev and not l[prior].min()<=c[i]<=h[prior].max() else
                  "against_hour" if not rev and s*(c[i]-current)<=0 else "pass")
        assert r.raw_side==s and r.gate_reason==reason and r.side==(s if reason=="pass" else 0)
        j,why = (None,"timeout") if r.side else (None,"filtered")
        if r.side:
            long = s==1
            body = slice(i-2,i+1)
            ceil,floor = max(h[body]),min(l[body])
            cap = max(h[i-23:i+1]) if long else min(l[i-23:i+1])
            for k in range(i+1,i+13):
                if not v[k]:
                    continue
                advancing = (c[k]>o[k]) if long else (c[k]<o[k])
                if rev:
                    if advancing and (l[k]<floor<c[k] if long else h[k]>ceil>c[k]):
                        j,why = k,"reclaim"
                        break
                    if advancing and (c[k]>ceil if long else c[k]<floor):
                        j,why = k,"reversal"
                        break
                    continue
                if r.regime=="expansion" and (c[k]<=max(h[prior]) if long else c[k]>=min(l[prior])):
                    why = "failed_expansion"
                    break
                if k>i+1 and v[k-1]:
                    if (min(c[k-1:k+1])>cap if long else max(c[k-1:k+1])<cap):
                        j,why = k,"breakout"
                        break
                    if advancing and (c[k-1]<c[i]<c[k] if long else c[k-1]>c[i]>c[k]):
                        j,why = k,"retest"
                        break
        assert why==r.entry_reason and (isnan(r.j) if j is None else j==r.j)
        assert isnan(r.confirmed_ms) if j is None else r.confirmed_ms==bars.t.iat[j]+STEP
    # Prefix-only recomputation of the actual module boundary, across periods and regimes.
    points = set(np.linspace(0,len(grid)-1,9,dtype=int))
    points.update(indices[0] for indices in grid.groupby("entry_reason").indices.values())
    for n in sorted(points):
        r = grid.iloc[n]
        past = bars.iloc[:r.i+1]
        states = classify(past).tail(1)
        assert states.iloc[0].regime==r.regime and states.iloc[0].bias==r.bias
        assert decide(past,states).iloc[0].side==r.side
        if r.side:
            stop = r.i+12 if pd.isna(r.j) else int(r.j)
            j,why = confirm(bars.iloc[:stop+1],r.i,r.side,r.regime)
            assert why==r.entry_reason and (j is None if pd.isna(r.j) else j==r.j)
    return len(points)


def legs_check(r,parts,updates,bars,slots):
    start = int(r.start)
    assert r.entry==bars.o.iat[start] and r.entry_ms==bars.t.iat[start] and bars.v.iat[start]>0
    if r.model in ("Team","Delay","DirectRisk"):
        path = {k:getattr(r,k) for k in ("initial","be","distance","target","ambiguous")}
        path["legs"] = [dict(j=a.j,price=a.price,weight=a.weight,reason=a.reason,at=a.at) for a in parts]
        path["moves"] = updates
        tick = .01 if r.venue=="bn" and r.t<1651363200000 else .1
        check_path(bars,r.i,start,r.side,r.regime,tick,path)
    else:
        assert len(parts)==1 and parts[0].at=="close" and parts[0].reason=="expiry"
        assert parts[0].j==r.i+48 and parts[0].price==bars.c.iat[r.i+48] and not updates
    assert sum(a.weight for a in parts)==1 and r.moves==len(updates)
    assert r.half==(len(parts)==2) and r.reason==parts[-1].reason
    assert r.exit_end_ms==parts[-1].exit_end_ms
    same(r.avg_exit,sum(a.weight*a.price for a in parts))
    for leg in parts:
        assert leg.exit_ms==bars.t.iat[leg.j]+(STEP if leg.at=="close" else 0)
        assert leg.exit_end_ms==leg.exit_ms+(STEP-1 if leg.at=="intrabar" else 0)
        assert r.entry_ms<=leg.exit_ms<=leg.exit_end_ms<=r.t+48*STEP
        # At most one settlement, exactly at expiry, never inside this four-hour slot.
        if leg.exit_end_ms%SLOT==0 and leg.exit_end_ms>r.entry_ms:
            rate,price,source = slots.get(leg.exit_end_ms,(np.nan,np.nan,"missing"))
            same(leg.funding,-r.side*leg.weight*rate*price*10000/r.entry)
            assert leg.mark_source==source
        else:
            assert leg.funding==0 and leg.mark_source=="none"
    payment = sum(a.funding for a in parts)
    same(payment,r.funding)
    same(sum(r.side*10000*(a.price-r.entry)*a.weight/r.entry for a in parts),r.gross)
    for fee,slip,net,full in ((5,2,r.net,r.funded),(10,5,r.stress,r.stress_funded)):
        pnl = 0.
        for a in parts:
            ratio = a.price/r.entry
            cost = (fee+slip)*(1+ratio)-r.side*(ratio-1)*fee*slip/10000
            pnl += a.weight*(10000*r.side*(ratio-1)-cost)
        same(net,pnl)
        same(full,pnl+payment)


def intervals(book,ref):
    early = book.query("period=='early'")
    raw = early.query("model=='Raw'").set_index("t")
    team = early.query("model=='Team'").set_index("t").loc[raw.index]
    flags = team.status.eq("fill")
    quarter = pd.to_datetime(raw.index,unit="ms").to_period("Q")
    p = flags.groupby([quarter,raw.regime,raw.side]).transform("sum")
    total = flags.groupby([quarter,raw.regime,raw.side]).transform("size")
    pnl = team.funded.fillna(0)
    gap = pnl-raw.funded*p/total
    dt = (raw.index-EARLY)//DAY
    n = (HISTORY-EARLY)//DAY
    ledger = np.column_stack([pnl,flags,gap,np.ones(len(pnl))])
    daily = ledger.reshape(n,6,4).sum(1)
    np.testing.assert_array_equal(dt,np.repeat(np.arange(n),6))
    gen = np.random.default_rng(2103)
    trials = []
    for _ in range(10000):
        days = (gen.integers(n,size=(n+29)//30)[:,None]+np.arange(30)).flatten()[:n]%n
        weights = np.bincount(days,minlength=n)
        a,b,c,d = weights@daily
        trials.append((a/b,c/d))
    np.testing.assert_allclose(ref.estimate,[pnl.sum()/flags.sum(),gap.mean()],atol=1e-8)
    np.testing.assert_allclose(ref[["lo","hi"]],np.quantile(trials,[.0125,.9875],axis=0).T,atol=1e-8)


def verify(folder,output):
    inputs_ok()
    decisions,book,legs,moves = [read(folder/(name+".csv.gz")) for name in ("decisions","trades","legs","moves")]
    assert not decisions.duplicated(["venue","i"]).any()
    assert not book.duplicated(["venue","i","model"]).any()
    assert len(book)==6*len(decisions)
    split,steps = defaultdict(list),defaultdict(list)
    for a in legs.itertuples():
        split[a.venue,a.i,a.model].append(a)
    for a in moves.itertuples():
        steps[a.venue,a.i,a.model].append(dict(j=a.j,stop=a.stop))
    checks = []
    for v in ("bn","okx"):
        bars,slots = load(v)
        grid = decisions[decisions.venue==v]
        np.testing.assert_array_equal(grid.t,np.arange(EARLY if v=="bn" else CROSS,END,48*STEP))
        prefixes = signals(bars,grid)
        data = book[book.venue==v]
        lookup = {a.i:a for a in grid.itertuples()}
        assert set(data.model)=={"Raw","Gate","Wait","Team","Delay","DirectRisk"}
        for r in data.itertuples():
            a = lookup[r.i]
            assert a.t==r.t and a.regime==r.regime and a.period==r.period
            assert r.side==(a.raw_side if r.model=="Raw" else a.side)
            need = r.model in ("Wait","Team","Delay")
            if not r.side or (need and isnan(a.j)):
                assert r.status=="skip" and isnan(r.entry)
                continue
            assert r.start==(a.j if need else r.i)+2+(r.model=="Delay")
            if r.status=="missing":
                assert (r.reason=="untradable_entry" and bars.v.iat[int(r.start)]==0) or (
                    r.reason=="untradable_expiry" and bars.v.iat[r.i+48]==0)
                continue
            assert r.status=="fill"
            key = v,r.i,r.model
            legs_check(r,split.pop(key),steps.pop(key,[]),bars,slots)
        checks.append(dict(venue=v,grid=len(grid),prefixes=prefixes,rows=len(data),
            fills=data.status.eq("fill").sum(),missing=data.status.eq("missing").sum(),
            legs=legs.venue.eq(v).sum(),moves=moves.venue.eq(v).sum()))
    assert not split and not steps
    intervals(book,read(folder/"intervals.csv"))
    pd.DataFrame(checks).to_csv(output,index=False,mode="x")
    print(checks)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,default=HERE/"results")
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    verify(args.results,args.output)
