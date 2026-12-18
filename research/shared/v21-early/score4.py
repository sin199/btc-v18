"""V21 fourth-round registered comparisons. Only deliberate skips count as zero."""
from argparse import ArgumentParser
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent/"v21-team"))
from market import DAY, CROSS, EARLY, HISTORY, END, read
from replay import export
from score import stats

FRESH = 1572566400000
MODELS = ("Early", "GateRun", "Team", "Delay", "Hold", "Stop", "Late", "Half")
PERIODS = {"fresh": ("bn", FRESH, EARLY), "early": ("bn", EARLY, HISTORY),
           "history": ("bn", HISTORY, END), "transfer": ("okx", CROSS, END),
           "bn_same": ("bn", CROSS, END)}


def measures(g, basis):
    # Keep the raw execution counts even if actual funding is unavailable.
    filled = g.status == "fill"
    known = ~filled | g[basis].notna()
    with np.errstate(invalid="ignore"):
        row = stats(g[known], basis)
    v = g.loc[filled, basis]
    row.update(grid=len(g), fills=filled.sum(), known_fills=v.count(),
               participation=filled.mean(), sum_bp=v.sum(),
               unknown_fees=g.loc[filled, "funded"].isna().sum(),
               funded=g.loc[filled, "funded"].mean(skipna=False))
    return row


def match(book, values):
    """Exact expected value of uniform within-cell sampling without replacement."""
    pair = values[["Early", "GateRun"]].dropna()
    gate = book[book.model=="GateRun"].set_index("t").loc[pair.index]
    taken = book[book.model=="Early"].set_index("t").loc[pair.index, "status"].eq("fill")
    pool = gate[gate.status=="fill"][["regime", "side"]].copy()
    assert taken[~taken.index.isin(pool.index)].sum()==0 and pool.side.isin([-1, 1]).all()
    dt = pd.to_datetime(pool.index, unit="ms", utc=True)
    pool["quarter"] = dt.strftime("%Y") + "-Q" + dt.quarter.astype(str)
    pool["taken"] = taken.loc[pool.index]
    pool["reference"] = pair.loc[pool.index, "GateRun"]
    pool["actual"] = pair.loc[pool.index, "Early"]
    groups = pool.groupby(["quarter", "regime", "side"])
    cells = groups.agg(eligible=("taken","size"), selected=("taken","sum"),
                       mean_gate=("reference","mean"), selected_sum=("actual","sum")).reset_index()
    cells["rate"] = cells.selected / cells.eligible
    cells["expected_sum"] = cells.selected * cells.mean_gate
    # Freeze these fractions before resampling. Non-eligible clocks still count.
    rate = groups.taken.transform("mean").reindex(pair.index, fill_value=0.)
    random = rate*pair.GateRun
    np.testing.assert_allclose(random.sum(), cells.expected_sum.sum(), atol=1e-8)
    gap = pair.Early-random
    result = dict(common=len(pair), excluded=len(values)-len(pair),
                  early=pair.Early.mean(), gate_run=pair.GateRun.mean(),
                  random=random.mean(), over_random=gap.mean())
    return cells, result, (pair.Early, taken, gap)


def effects(book, values, result):
    for model in ("GateRun", "Team", "Hold", "Stop", "Half", "Delay"):
        delta = values.Early-values[model]
        result["vs_"+model] = delta.mean()
        result["n_"+model] = delta.count()
    # When Late passes, compare both executions. Otherwise it forgoes Early.
    common = values[["Early","Late"]].dropna()
    status = book.pivot(index="t", columns="model", values="status").loc[common.index]
    late = status.Late=="fill"
    direct = status.Early=="fill"
    assert (direct | ~late).all()
    saving = -common.Early.where(direct & ~late, 0.)
    timing = (common.Late-common.Early).where(late, 0.)
    np.testing.assert_allclose(saving+timing, common.Late-common.Early, atol=1e-8)
    result.update(wait_common=len(common), late_fills=late.sum(), dropped=(direct & ~late).sum(),
                  avoided_losses=(saving>0).sum(), missed_winners=(saving<0).sum(),
                  skipped_contribution=saving.mean(), timing_contribution=timing.mean(),
                  wait_total=(common.Late-common.Early).mean(), timing_per_fill=timing[late].mean())
    return result


def intervals(net, taken, gap):
    size = (EARLY-FRESH)//DAY
    days = (net.index-FRESH)//DAY
    starts = np.random.default_rng(2104).integers(size, size=(10000,(size+13)//14))
    draw = ((starts[:,:,None]+np.arange(14)) % size).reshape(10000,-1)[:,:size]

    def sample(x):
        return np.bincount(days, weights=x, minlength=size)[draw].sum(axis=1)

    for name, y, n in [("net_per_trade",net,taken), ("gap_per_grid",gap,np.ones(len(gap)))]:
        den = sample(n)
        valid = den>0
        draws = sample(y)[valid]/den[valid]
        lo, hi = np.quantile(draws,[.0125,.9875]) if len(draws) else (np.nan,np.nan)
        yield dict(test=name, estimate=y.sum()/n.sum() if n.sum() else np.nan,
                   lo=lo, hi=hi, valid=len(draws))


def verdict(table, tests):
    primary = table[table.model=="Early"].set_index("period")
    fresh = primary.loc["fresh"]
    delay = table.query("period=='fresh' and model=='Delay'").iloc[0]
    checks = dict(intervals=(tests.lo>0).all() and tests.valid.min()>=9900,
                  enough=fresh.fills>=50, complete=fresh.missing==0 and fresh.unknown_fees==0,
                  ex_top3=fresh.ex_top3>0, cost=fresh.stress_bp>0, delay=delay.funded>0,
                  early=primary.loc["early","funded"]>0, history=primary.loc["history","funded"]>0,
                  transfer=primary.loc["transfer","net"]>0)
    return pd.DataFrame([dict(**checks, candidate=all(checks.values()))])


def calculate(book):
    assert set(book.model)==set(MODELS) and set(book.status)<={"skip","fill","missing"}
    book = book.sort_values("t").copy()
    book["year"] = pd.to_datetime(book.t, unit="ms", utc=True).dt.year
    summary, details, delta, cells = [], [], [], []
    for period, (venue, start, end) in PERIODS.items():
        basis = "net" if period in ("bn_same","transfer") else "funded"
        tag = dict(period=period,basis=basis)
        g = book[(book.venue==venue)&(book.t>=start)&(book.t<end)].copy()
        assert (g.period==("history" if period=="bn_same" else period)).all()
        g["value"] = g[basis].where(g.status=="fill").mask(g.status=="skip",0.)
        values = g.pivot(index="t",columns="model",values="value")
        np.testing.assert_array_equal(values.index,np.arange(start,end,DAY//6))
        assert len(g)==len(values)*len(MODELS)
        for model, sub in g.groupby("model"):
            summary.append(dict(**tag,model=model,**measures(sub,basis)))
            if model!="Early":
                continue
            valid = sub.value.count()
            for by in ("year","regime","gate_side","reason"):
                subset = sub[sub.status=="fill"] if by=="reason" else sub
                for name, chunk in subset.groupby(by):
                    metrics = measures(chunk,basis)
                    details.append(dict(**tag,model=model,by=by,group=name,**metrics,
                                        contribution_bp=metrics["sum_bp"]/valid if valid else np.nan))
        strata, result, inputs = match(g,values)
        cells.append(strata.assign(**tag))
        delta.append(dict(**tag,**effects(g,values,result)))
        if period=="fresh":
            tests = pd.DataFrame(intervals(*inputs))

    summary = pd.DataFrame(summary)
    return dict(summary=summary,details=pd.DataFrame(details),effects=pd.DataFrame(delta),
                strata=pd.concat(cells,ignore_index=True),intervals=tests,verdict=verdict(summary,tests))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--output",type=Path,required=True)
    folder = cli.parse_args().output
    if not __debug__:
        raise RuntimeError("Keep assertions enabled")
    tables = calculate(read(folder/"trades.csv.gz"))
    for name in tables:
        if (folder/(name+".csv")).exists():
            raise FileExistsError(name)
    for name, table in tables.items():
        export(table,folder/(name+".csv"))
    print(tables["intervals"].to_string(index=False))
    print(tables["verdict"].to_string(index=False))
