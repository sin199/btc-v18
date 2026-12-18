"""Reconstruct five-minute prefixes, compare every execution and re-estimate scores."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

import check5
import verify_stats5
from replay5 import (DAY, END, HISTORY, START, VENUES, dataset, inputs, read, save,
                     select, signals)


def truncated(bars,slots,grid):
    points = set(np.linspace(0,len(grid)-1,16,dtype=int))
    for indices in grid.groupby(["period","trend","tilt"]).indices.values():
        points.add(indices[0])
    t = bars.t.to_numpy()
    for j in sorted(points):
        r = grid.iloc[j]
        prior = bars.iloc[:t.searchsorted(r.t)]
        known = pd.Series({k:v[0] for k,v in slots.items() if k<r.t})
        snapshot = select(signals(prior).tail(1),known)
        assert snapshot.index[0]==r.t
        a = snapshot.iloc[0]
        assert (a.side,a.trend,a.tilt,a.why)==(r.side,r.trend,r.tilt,r.why)
        for key in ["normal_bp","recent_bp","adx14","close"]:
            assert a[key]==r[key]
    return len(points)


def run(folder,out):
    inputs()
    grids,books = [read(folder/(name+".csv.gz")) for name in ("decisions","trades")]
    assert set(grids.venue)==set(books.venue)==set(VENUES)
    rows = []
    for v in VENUES:
        bars,slots = dataset(v)
        grid = grids[grids.venue==v].reset_index(drop=True)
        book = books[books.venue==v].reset_index(drop=True)
        lower = START if v=="binance" else HISTORY
        np.testing.assert_array_equal(grid.t,np.arange(lower,END,DAY))
        for series in (grid,book):
            np.testing.assert_array_equal(series.period,np.where(series.t<HISTORY,"early",v))
        check5.check(bars,slots,grid,book)
        n = truncated(bars,slots,grid)
        active = book[book.status=="fill"]
        assert active.missing_count.eq(0).all()
        s = active[active.model=="Signal"]
        reverse = active[active.model=="Reverse"]
        np.testing.assert_array_equal(s.t,reverse.t)
        np.testing.assert_allclose(s.gross,-reverse.gross,atol=1e-8)
        np.testing.assert_allclose(s.funding,-reverse.funding,atol=1e-8)
        for _,g in active.groupby("model"):
            assert (g.entry_ms.to_numpy()[1:]>g.exit_ms.to_numpy()[:-1]).all()
        rows.append(dict(venue=v,days=len(grid),prefixes=n,rows=len(book),fills=len(active),
                         skips=book.status.eq("skip").sum(),missing=book.status.eq("missing").sum(),
                         settlements=3*len(active),candidate_fills=len(s)))
    verify_stats5.check(books,read(folder/"summary.csv"),read(folder/"intervals.csv"))
    report = pd.DataFrame(rows)
    save(report,out)
    print(report.to_string(index=False))
    print("18 groups and four paired intervals verified")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    run(args.results,args.output)
