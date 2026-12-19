"""Cross-check additional dates, complete calendars, aggregates and review tables."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from collect10 import STEP, END, STOP, SLOT, ROOT, extend
from market6 import HISTORY, VENUES, read, venue_data
from audit10 import OLD, _states, _pricing, _verify, _effects
import audit9


def extra(folder,grid):
    main = grid.loc[grid.period=="main"]
    add = read(folder/"new_grid.csv")
    np.testing.assert_array_equal(add[add.period=="context"].t,[END-SLOT//2])
    assert (add[add.period=="extension"].t>=END).all()
    aligned = pd.concat([main,add],ignore_index=True).assign(period="extended")
    markets = extend(venue_data("main"),ROOT/"inputs")
    clocks = [aligned.loc[aligned["shift"]==k] for k in (0,4)]
    with patch.dict(audit9.PERIODS,{"extended":(HISTORY,STOP)}):
        for k,g in zip((0,4),clocks,strict=True):
            audit9._verify_grid(g,markets,"extended",k)
    book = read(folder/"extension.csv.gz")
    assert book.period.eq("extension").all() and not book.duplicated(["venue","t","side"]).any()
    lookup = {(r.venue,r.t,r.side):r for r in book.itertuples()}
    for r,s,flags in _states(*clocks):
        if r.t<END:
            continue
        for v,(bars,slots) in markets.items():
            key = v,r.t,s
            i = (r.t-int(bars.t.iat[0]))//STEP
            path = bars.iloc[i:i+144][["o","c","v"]].to_numpy()
            cash = _pricing(path,s,getattr(r,v+"_atr"),slots[r.t+SLOT])
            _verify(key,lookup.pop(key),{**flags,**cash,**_effects(flags,cash["late_funded"])})
    assert not lookup
    return book,aligned


def check_tables(folder):
    if not __debug__:
        raise RuntimeError("Keep assertions enabled")
    grid = read(OLD/"results/grid.csv.gz")
    tail,expanded = extra(folder,grid)
    book = pd.concat([read(folder/"ledger.csv.gz"),tail],ignore_index=True)
    all_slots = read(folder/"opportunities.csv.gz")
    assert not all_slots.duplicated(["period","t","side"]).any()
    assert len(all_slots)==2*(1736+5429+8)
    for period,a in all_slots.groupby("period"):
        hist = grid[grid.period==period] if period!="extension" else expanded
        previous = hist[hist["shift"]==0].set_index("t").episode
        wanted = previous.reindex(a.t-SLOT,fill_value=-1).to_numpy()
        np.testing.assert_array_equal(a.source_episode,np.where(a.memory0,wanted,-1))
    flags = [f"s{i:03b}" for i in range(8)]
    neutral = all_slots[~all_slots.trend0&~all_slots.trend4]
    assert not neutral[flags].any().any()
    for v in VENUES:
        keys = ["period","t","side"]
        keep = ~all_slots.index.isin(neutral.index)
        x = all_slots.loc[keep].set_index(keys).sort_index()
        y = book[book.venue==v].set_index(keys).sort_index()
        pd.testing.assert_frame_equal(x,y[x.columns],check_exact=True)
    table = read(folder/"portfolios.csv")
    assert len(table)==240
    for r in table.itertuples():
        g = book[(book.period==r.period)&(book.venue==r.venue)&
                 (book.window==r.window)&(book.side==r.side)]
        trades = g.loc[g[r.state],r.clock+"_funded"]
        slots = all_slots[(all_slots.period==r.period)&(all_slots.window==r.window)&
                          (all_slots.side==r.side)]
        assert len(slots)==r.slots==r.complete and trades.notna().all()
        assert len(trades)==r.n==r.selected and r.missing==0
        np.testing.assert_allclose([r.total,r.mean,r.per_slot],
                                   [trades.sum(),trades.mean(),trades.sum()/len(slots)],atol=1e-9)
    risk = read(folder/"risk.csv").set_index("venue")
    review = read(folder/"review.csv")
    for v in VENUES:
        g = book[(book.period=="main")&(book.venue==v)&(book.window=="open")&(book.side==-1)]
        z = g[g.s110]
        y = z.late_funded
        r = risk.loc[v]
        assert len(z)==r.fills and z.source_episode.nunique()==r.episodes
        ordered = z.groupby("source_episode").late_funded.sum().sort_values()
        remain = z.source_episode.isin(ordered.index[:-2])
        np.testing.assert_allclose([r.mean110,r.stress,r.delay,r.ex2,r.ex3],
                                   [y.mean(),z.late_stress_funded.mean(),z.delay_funded.mean(),
                                    y[remain].mean(),y.nsmallest(len(y)-3).mean()],atol=1e-9)
        orig = g.loc[g.s000,"early_funded"]
        group = review[review["交易所"]==("币安" if v=="bn" else "Bybit")]
        assert len(group)==sum(g.s000|g.s110|g.s111)
        np.testing.assert_allclose(group["110相对原立即执行增量基点"].sum(),y.sum()-orig.sum(),
                                   atol=len(group)*5.1e-5,rtol=0)
        cuts = read(folder/"losses.csv")
        cuts = cuts[cuts.venue==v]
        assert cuts.n.sum()==len(orig) and cuts.loss100.sum()==(orig<=-100).sum()
        assert cuts.caught.sum()==((orig<=-100)&~g.loc[g.s000,"trend4"]).sum()
        events = read(folder/"episodes.csv")
        events = events[events.venue==v]
        np.testing.assert_allclose(events.delta.sum(),y.sum()-orig.sum(),atol=1e-9)
        causes = read(folder/"causes.csv")
        np.testing.assert_allclose(causes.loc[causes.venue==v,"contribution"].sum(),
                                   y.sum()-g.loc[g.s000,"late_funded"].sum(),atol=1e-9)
    print("Additional signals and fills,",len(all_slots),"directional slots,",
          len(table),"portfolios and",len(review),"review rows verified")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    check_tables(cli.parse_args().folder)
