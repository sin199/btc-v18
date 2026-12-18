"""Audit the entire book and quantify the effect of the disputed Bybit closes."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

import audit6
import verify_stats6
from market6 import (DAY, PERIODS, PREVIOUS, SLOT, VENUES, earlier_bybit, inputs,
                     read, save, venue_data)
from replay6 import decisions, states, value


def reference(grid,book):
    prior = read(PREVIOUS/"results/decisions.csv.gz")
    trades = read(PREVIOUS/"results/trades.csv.gz")
    daily = grid[grid.t%DAY==0].set_index("t")
    for v,venue in zip(VENUES,["binance","bybit"],strict=True):
        old = prior[prior.venue==venue].set_index("t")
        overlap = daily.index.intersection(old.index)
        if v=="bn":
            assert len(overlap)==len(daily)
        else:
            assert len(overlap)==1810
        for col in ["side","tilt","trend","close","recent_bp","normal_bp","adx14"]:
            np.testing.assert_array_equal(daily.loc[overlap,v+"_"+col],old.loc[overlap,col])
        own = trades[(trades.model=="Signal")&(trades.venue==venue)].set_index("t").loc[overlap]
        both = book[(book.window=="day")&(book.venue==v)].set_index("t").loc[overlap]
        match = both.group=="agree"
        assert (both.period.eq("main")&match).sum()==92
        assert ((own.status=="fill")==(daily.loc[overlap,v+"_side"]!=0)).all()
        # Same local decision, including the original 92 shared dates.
        active = own.status.eq("fill") & ~both.group.eq("opposite")
        cols = ["side","entry","exit","entry_ms","exit_ms","gross","net","funding","funded","stress_funded"]
        np.testing.assert_array_equal(own.loc[active,cols],both.loc[active,cols])


def prefixes(bars,slots,grid,v):
    chosen = set(np.linspace(0,len(grid)-1,12,dtype=int))
    chosen.update(x[0] for x in grid.groupby(["group","side"]).indices.values())
    for n in sorted(chosen):
        row = grid.iloc[n]
        t = int(row.t)
        past = bars.iloc[:bars.t.searchsorted(t)]
        paid = {k:s for k,s in slots.items() if k<t}
        single = states(past,paid,t,t+SLOT).iloc[0]
        for col in ["side","trend","tilt","close","recent_bp","normal_bp","adx14"]:
            assert single[col]==row[v+"_"+col]
    return len(chosen)


def sensitivity(data,grid,base):
    output = []
    for variant in ("minute","four"):
        altered = dict(data,by=earlier_bybit(variant))
        alternate = decisions("early",altered)
        cols = ["t","by_tilt","by_trend","by_side","group","side","consensus"]
        pd.testing.assert_frame_equal(grid[cols],alternate[cols],check_exact=True)
        replay = value(alternate,"by",*altered["by"])
        audit6.check(*altered["by"],alternate,replay,"by")
        for (window,group),g in base[base.status=="fill"].groupby(["window","group"]):
            alt = replay.loc[g.index]
            np.testing.assert_array_equal(g.t,alt.t)
            diff = (g.funded-alt.funded).abs()
            output.append(dict(source=variant,window=window,group=group,signals=len(g),
                               changed=int((diff>1e-8).sum()),max_change_bp=diff.max(),
                               original_bp=g.funded.mean(),revised_bp=alt.funded.mean(),
                               loss_flips=int(((g.funded<=-100)!=(alt.funded<=-100)).sum())))
    return pd.DataFrame(output)


def check_summary(book,folder):
    summary = read(folder/"summary.csv")
    assert len(summary)==2*3*2*4
    data = book[book.status=="fill"].copy()
    data["large"] = data.funded<=-100
    keys = ["period","window","venue","group"]
    groups = data.groupby(keys)
    for r in summary.itertuples():
        key = tuple(getattr(r,c) for c in keys)
        if key not in groups.indices:
            assert r.fills==0
            continue
        g = groups.get_group(key)
        assert len(g)==r.fills and r.large_losses==g.large.sum()
        np.testing.assert_allclose([r.trade_bp,r.total_bp,r.large_rate,r.delay_bp,r.stress_bp,r.ex_top3],
            [g.funded.mean(),g.funded.sum(),g.large.mean(),g.delay_funded.mean(skipna=False),
             g.stress_funded.mean(),g.funded.nsmallest(max(0,len(g)-3)).mean()],atol=1e-8)
    for r in read(folder/"contrasts.csv").itertuples():
        z = data[(data.period==r.period)&(data.window==r.window)&(data.venue==r.venue)]
        dt = pd.to_datetime(z.t,unit="ms",utc=True)
        z = z.assign(year=dt.dt.year,hour=dt.dt.hour)
        a,b = z[z.group=="agree"],z[z.group=="split"]
        want = b.groupby(["year","hour","side"])[["funded","large"]].mean()
        common = a.join(want,on=["year","hour","side"],rsuffix="_split").dropna(subset=["funded_split"])
        assert len(common)==r.matched and len(a)-len(common)==r.unsupported
        np.testing.assert_allclose([r.gap_bp,r.loss_gap,r.skip_split_bp,r.matched_gap_bp,r.matched_loss_gap],
             [a.funded.mean()-b.funded.mean(),b.large.mean()-a.large.mean(),-b.funded.sum(),
              (common.funded-common.funded_split).mean(),(common.large_split-common.large).mean()],atol=1e-8)


def run(folder,output):
    inputs()
    grid,book = [read(folder/(s+".csv.gz")) for s in ("decisions","trades")]
    assert set(grid.period)==set(book.period)==set(PERIODS)
    assert set(book.venue)==set(VENUES)
    np.testing.assert_array_equal(grid.consensus,np.where(grid.group=="agree",grid.side,0))
    reference(grid,book)
    checks = []
    for period,(lo,hi) in PERIODS.items():
        data = venue_data(period)
        g = grid[grid.period==period].reset_index(drop=True)
        np.testing.assert_array_equal(g.t,np.arange(lo,hi,SLOT))
        for v in VENUES:
            b = book[(book.period==period)&(book.venue==v)].reset_index(drop=True)
            np.testing.assert_array_equal(b.window,np.where(b.hours==24,"day",
                                          np.where(b.t%DAY==0,"other","open")))
            np.testing.assert_array_equal(b.consensus,np.where(b.group=="agree",b.side,0))
            audit6.check(*data[v],g,b,v)
            count = prefixes(*data[v],g,v)
            filled = b[b.status=="fill"]
            checks.append(dict(period=period,venue=v,decisions=len(g),prefixes=count,rows=len(b),
                fills=len(filled),skips=b.status.eq("skip").sum(),missing=b.status.eq("missing").sum(),
                settlements=int(filled.hours.sum()//8),approximations=int(filled.approx_count.sum())))
            if period=="early" and v=="by":
                changes = sensitivity(data,g,b)
    check_summary(book,folder)
    verify_stats6.check(book,read(folder/"intervals.csv"))
    output.mkdir(parents=True)
    summary = pd.DataFrame(checks)
    save(summary,output/"counts.csv")
    save(changes,output/"sensitivity.csv")
    print(summary.to_string(index=False))
    print("Verified original decisions, daily prices, both cost scenarios and all three intervals")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    run(args.results,args.output)
