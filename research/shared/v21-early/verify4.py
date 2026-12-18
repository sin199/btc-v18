"""Audit the four replay ledgers, costs, control matches and both paired intervals."""
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

import clock4
import paths4
import crosscheck4
from replay4 import (HERE, OLD, SESSIONS, MODELS, START, STEP, SLOT, validate_inputs,
                     dataset, decisions, read, export)
from market import DAY, EARLY


def same(x,y):
    np.testing.assert_allclose(x,y,atol=1e-7,rtol=1e-11,equal_nan=True)


def legacy(grid,book):
    for name,source in [("decisions",grid),("trades",book)]:
        old = read(OLD/"results"/(name+".csv.gz"))
        new = source[source.period!="fresh"]
        if name=="trades":
            old = old[old.model=="Team"]
            new = new[new.model=="Team"]
        pd.testing.assert_frame_equal(old.reset_index(drop=True),
                                      new[old.columns].reset_index(drop=True),check_exact=True)


def sensitivity(bars):
    alternative = bars.copy()
    audit = read(HERE/"inputs/reconciliation.csv").query("source=='1m_to_5m'")
    idx = bars.t.isin(audit.t)
    np.testing.assert_array_equal(bars.t[idx],audit.t)
    alternative.loc[idx,list("ohlcv")] = audit[list("ohlcv")].to_numpy()
    assert (bars[idx].to_numpy()!=alternative[idx].to_numpy()).any()
    a = decisions("fresh",bars)
    b = decisions("fresh",alternative)
    pd.testing.assert_frame_equal(a,b,check_exact=True)
    return len(a)


def paper(bars,grid):
    first = grid[grid.selected!=0].iloc[0]
    with TemporaryDirectory() as tmp:
        sample = Path(tmp)/"closed.csv"
        bars.iloc[:first.i+3].to_csv(sample,index=False)
        for step,status in enumerate(["waiting_entry","entry_boundary","expired_no_chase"]):
            x = clock4.snapshot(sample,first.venue,int(first.t)+step*STEP)
            assert x["trade_allowed"] is False and x["status"]==status
            assert x["side"]==first.selected and x["entry_ms"]==first.t+STEP
            assert x["signal_ms"]==first.t and x["regime"]==first.regime
    return 3


def entries(bars,grid,book):
    assert set(book.model)==set(MODELS) and len(book)==len(grid)*len(MODELS)
    assert not book.duplicated(["venue","t","model"]).any()
    ref = dict(zip(grid.t,grid.itertuples()))
    time,price,volume = (bars[k].to_numpy() for k in ("t","o","v"))
    previous = defaultdict(int)
    for r in book.itertuples():
        d = ref[r.t]
        assert (r.i,r.venue,r.period,r.raw_side,r.regime)==(d.i,d.venue,d.period,d.raw_side,d.regime)
        assert (r.gate_side,r.selected)==(d.side,d.selected)
        assert r.side==(d.side if r.model in ("GateRun","Team") else d.selected)
        wait = r.model in ("Team","Late")
        if not r.side or (wait and pd.isna(d.confirmed_ms)):
            reason = d.entry_reason if r.side else d.selection_reason if d.side else d.gate_reason
            assert r.status=="skip" and r.reason==reason and pd.isna(r.start) and pd.isna(r.entry)
            continue
        expected = (d.confirmed_ms if wait else d.t)+STEP*(2 if r.model=="Delay" else 1)
        i = int(r.start)
        assert r.start==i and time[i]==expected and time[i]>previous[r.model]
        if r.status=="missing":
            assert pd.isna(r.net) and pd.isna(r.entry_ms)
            if r.reason=="untradable_entry":
                assert not volume[i]
            else:
                assert r.reason=="untradable_expiry" and not volume[d.i+48]
                # Only the unselected GateRun control encounters an unpriced deadline.
                assert r.model=="GateRun" and not d.selected
                scale = 100 if r.venue=="bn" and r.t<1651363200000 else 10
                series = [np.rint(bars[k].to_numpy()*scale).astype(np.int64) for k in "ohlc"]
                paths4._full(r,scale,series,volume)
            continue
        assert r.status=="fill" and volume[i]>0 and r.entry==price[i] and r.entry_ms==expected
        previous[r.model] = r.exit_end_ms


def costs(fills,legs,slots):
    parts = defaultdict(list)
    for a in legs.itertuples():
        parts[a.t,a.model].append(a)
    cash = []
    for r in fills.itertuples():
        gross = net = stress = funding = 0.
        for a in parts.pop((r.t,r.model)):
            assert a.period==r.period
            change = (a.price-r.entry)/r.entry
            movement = change*10000*r.side
            gross += a.weight*movement
            # Trading costs expanded algebraically on both legs and each executed share.
            def pnl(fee,slip):
                return movement-(fee+slip)*(2+change)+r.side*change*fee*slip/10000
            net += a.weight*pnl(5,2)
            stress += a.weight*pnl(10,5)
            payment = 0.
            if a.exit_end_ms%SLOT==0:
                assert a.exit_end_ms==r.t+48*STEP and a.at=="close"
                rate,mark,source = slots.get(a.exit_end_ms,(np.nan,np.nan,"missing"))
                assert a.mark_source==source
                payment = -a.weight*r.side*rate*10000*(mark/r.entry)
            else:
                assert a.mark_source=="none"
            funding += payment
            cash.append((a.funding,payment))
        cash.extend(zip((r.gross,r.net,r.stress,r.funding,r.funded,r.stress_funded),
                        (gross,net,stress,funding,net+funding,stress+funding)))
    assert not parts
    same(*zip(*cash))


def inference(folder,book):
    pair = book[(book.period=="fresh") & book.model.isin(["GateRun","Early"])]
    assert not pair.status.eq("missing").any()
    base = pair[pair.model=="GateRun"].set_index("t")
    early = pair[pair.model=="Early"].set_index("t").loc[base.index]
    taken = early.status.eq("fill")
    pool = base[base.status=="fill"]
    pd.testing.assert_series_equal(early.loc[taken,"funded"],pool.loc[taken[taken].index,"funded"])
    dates = pd.to_datetime(pool.index,unit="ms",utc=True)
    expected = pd.Series(0.,index=base.index)
    for _,g in pool.groupby([dates.year,(dates.month-1)//3,pool.regime,pool.side]):
        expected.loc[g.index] = g.funded*taken.loc[g.index].sum()/len(g)
    total = early.funded.fillna(0)
    daily = pd.DataFrame(dict(net=total,taken=taken,gap=total-expected,n=1)).groupby(
        (early.index-START)//DAY).sum()
    size = (EARLY-START)//DAY
    assert len(daily)==size and daily.n.eq(6).all()
    rng = np.random.default_rng(2104)
    weights = np.zeros((10000,size),dtype=int)
    for row in weights:
        for offset in range(0,size,14):
            k = rng.integers(size)
            idx = (k+np.arange(min(size-offset,14)))%size
            row[idx] += 1
    tab = read(folder/"intervals.csv").set_index("test")
    for key,num,den in [("net_per_trade","net","taken"),("gap_per_grid","gap","n")]:
        y,n = (weights@daily[[num,den]].to_numpy(float)).T
        valid = n>0
        a,b = np.percentile(y[valid]/n[valid],[1.25,98.75])
        same(tab.loc[key,["estimate","lo","hi","valid"]].to_numpy(float),
             [daily[num].sum()/daily[den].sum(),a,b,valid.sum()])


def run(folder,output):
    validate_inputs()
    tables = [read(folder/(key+".csv.gz")) for key in ("decisions","trades","legs","moves")]
    legacy(*tables[:2])
    summary = []
    dates = {"fresh":["fresh"],"bn":["early","history"],"okx":["transfer"]}
    for name in SESSIONS:
        bars,slots = dataset(name)
        grid,book,legs,moves = [df[df.period.isin(dates[name])].reset_index(drop=True) for df in tables]
        prefixes = crosscheck4.check(bars,grid)
        count = sensitivity(bars) if name=="fresh" else 0
        boundaries = paper(bars,grid)
        entries(bars,grid,book)
        fills = book[book.status=="fill"].reset_index(drop=True)
        paths4.check(bars,fills,legs,moves)
        costs(fills,legs,slots)
        summary.append(dict(session=name,selection_prefixes=len(grid),indicator_prefixes=prefixes,
            paper_clocks=boundaries,warmup_comparisons=count,prior_clocks=len(grid) if name!="fresh" else 0,
            rows=len(book),fills=len(fills),skips=(book.status=="skip").sum(),
            unpriced=(book.status=="missing").sum(),legs=len(legs),moves=len(moves),
            primary_fills=fills.model.eq("Early").sum()))
    assert sum(row["rows"] for row in summary)==len(tables[1])
    inference(folder,tables[1])
    report = pd.DataFrame(summary)
    export(report,output)
    print(report.to_string(index=False))
    print("Both paired intervals verified")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    run(args.results,args.output)
