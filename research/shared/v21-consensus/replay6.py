"""Freeze decisions before simulating independent historical holding windows."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from agreement6 import combine
from market6 import DAY, SLOT, PERIODS, VENUES, inputs, save, venue_data
from settle6 import price
from states6 import states


def decisions(period,data):
    begin,end = PERIODS[period]
    grid = combine(*(states(*data[v],begin,end) for v in VENUES))
    grid.insert(0,"period",period)
    # A direction on a control day is used only for the counterfactual.
    grid["consensus"] = np.where(grid.group.eq("agree"),grid.side,0)
    np.testing.assert_array_equal(grid.t,np.arange(begin,end,SLOT))
    return grid


def value(grid,venue,bars,slots):
    rows = []
    for r in grid.itertuples():
        for hours in ((8,24) if r.t%DAY==0 else (8,)):
            window = "day" if hours==24 else "other" if r.t%DAY==0 else "open"
            row = dict(period=r.period,t=r.t,venue=venue,window=window,hours=hours,
                       group=r.group,side=r.side,consensus=r.consensus)
            if not r.side:
                row.update(status="skip",reason=r.group)
            else:
                row.update(price(bars,slots,r.t,r.side,hours))
                if row["status"]=="fill":
                    lag = price(bars,slots,r.t,r.side,hours,delay=10)
                    row.update(delay_funded=lag["funded"],delay_status=lag["status"])
            rows.append(row)
    table = pd.DataFrame(rows)
    assert not table.duplicated(["t","hours"]).any()
    filled = table[table.status=="fill"]
    assert np.isfinite(filled[["gross","net","funding","funded","stress_funded"]]).all().all()
    for _,part in filled.groupby("hours"):
        assert (part.exit_ms.to_numpy()[:-1]<part.entry_ms.to_numpy()[1:]).all()
    return table


def run(folder):
    inputs()
    markets = {k:venue_data(k) for k in PERIODS}
    grids = {p:decisions(p,markets[p]) for p in PERIODS}
    folder.mkdir(parents=True)
    save(pd.concat(grids.values(),ignore_index=True),folder/"decisions.csv.gz")
    tables = [value(grids[p],v,*markets[p][v]) for p in PERIODS for v in VENUES]
    save(pd.concat(tables,ignore_index=True),folder/"trades.csv.gz")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--output",type=Path,required=True)
    run(cli.parse_args().output)
