"""Post-score attribution of waiting and a no-future snapshot demonstration."""
from argparse import ArgumentParser
import json
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd

from market import HERE, STEP, CROSS, load, read
from snapshot import snapshot


def split_wait(results):
    # Restrict to the very same complete clocks used in the registered decomposition.
    book = read(results/"trades.csv.gz")
    for g in read(results/"effects.csv").itertuples():
        mask = ((book.venue=="bn")&(book.t>=CROSS) if g.period=="bn_same" else book.period==g.period)
        sub = book[mask].copy()
        sub["value"] = sub[g.basis].mask(sub.status=="skip",0)
        grid = sub.pivot(index="t",columns="model",values="value").dropna()
        status = sub.pivot(index="t",columns="model",values="status").loc[grid.index]
        took = status.Team=="fill"
        assert took.equals(status.Wait=="fill") and len(grid)==g.common
        dropped = (status.Gate=="fill") & ~took
        saving = -grid.Gate.where(dropped,0.)
        timing = (grid.Wait-grid.Gate).where(took,0.)
        np.testing.assert_allclose(saving+timing,grid.Wait-grid.Gate,atol=1e-8)
        assert np.isclose(g.wait,saving.mean()+timing.mean())
        exits = (grid.Team-grid.Wait)[took]
        yield dict(period=g.period,basis=g.basis,grid=len(grid),took=took.sum(),
                   missed_winners=(saving<0).sum(),avoided_losses=(saving>0).sum(),
                   skipped_contribution=saving.mean(),timing_contribution=timing.mean(),
                   wait_total=g.wait,direct_for_taken=grid.Gate[took].mean(),
                   delayed_for_taken=grid.Wait[took].mean(),timing_per_fill=timing[took].mean(),
                   exit_per_fill=exits.mean(),exit_better=(exits>0).sum(),exit_worse=(exits<0).sum())


def latency(results):
    # Diagnostic only. The first open adjacent to a confirmation is not a promised fill.
    book = read(results/"trades.csv.gz")
    for venue in ("bn","okx"):
        bars,_ = load(venue)
        periods = ("early","history","bn_same") if venue=="bn" else ("transfer",)
        for period in periods:
            g = book[book.venue==venue]
            g = g[g.t>=CROSS] if period=="bn_same" else g[g.period==period]
            valid = g[g.status=="missing"].i.unique()
            g = g[~g.i.isin(valid)]
            wait = g[(g.model=="Wait")&(g.status=="fill")].set_index("i")
            direct = g[g.model=="Gate"].set_index("i").loc[wait.index]
            assert direct.entry.notna().all() and direct.avg_exit.equals(wait.avg_exit)
            include = period in ("early","history")
            col = "funded" if include else "net"
            idx = wait.start.to_numpy(int)-1
            assert (bars.v.to_numpy()[idx]>0).all()
            def mark(x):
                s = wait.side
                open_px = x*(1+s*.0002)
                end_px = wait.avg_exit*(1-s*.0002)
                net = (10000*s*(end_px-open_px)-5*(open_px+end_px))/x
                return net+wait.funding*wait.entry/x if include else net
            np.testing.assert_allclose(mark(direct.entry),direct[col],atol=1e-7,rtol=0)
            np.testing.assert_allclose(mark(wait.entry),wait[col],atol=1e-7,rtol=0)
            instant = mark(bars.o.to_numpy()[idx])
            yield dict(period=period,basis=col,n=len(wait),direct=direct[col].mean(),
                       at_confirmation=instant.mean(),after_delay=wait[col].mean(),
                       to_confirmation=(instant-direct[col]).mean(),
                       extra_five_minutes=(wait[col]-instant).mean())


def example(results):
    # Use the first confirmed opportunity by UTC, irrespective of its outcome.
    table = read(results/"decisions.csv.gz")
    row = table[(table.period=="early")&table.j.notna()].sort_values("t").iloc[0]
    bars,_ = load(row.venue)
    through = int(row.j)+3
    res = []
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)/"candles.csv"
        bars.iloc[:through].to_csv(path,index=False)
        for i in range(row.i,through):
            out = snapshot(path,row.venue,int(bars.t.iat[i])+STEP)
            assert (out["regime"],out["side"],out["trade_allowed"])==(row.regime,row.side,False)
            if i<row.j:
                assert out["status"]=="waiting_confirmation" and out["confirmed_ms"] is None
            else:
                assert out["confirmed_ms"]==row.confirmed_ms
                assert out["entry_ms"]==row.confirmed_ms+STEP
            res.append(out)
    assert [a["status"] for a in res[-3:]]==["waiting_entry","entry_boundary","expired_no_chase"]
    return res


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,default=HERE/"results")
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    rows = pd.DataFrame(split_wait(args.results))
    snapshots = example(args.results)
    args.output.mkdir(parents=True)
    rows.to_csv(args.output/"wait.csv",index=False,float_format="%.15g")
    pd.DataFrame(latency(args.results)).to_csv(args.output/"latency.csv",index=False,float_format="%.15g")
    (args.output/"example.json").write_text(json.dumps(snapshots,indent=2,allow_nan=False)+"\n")
    print(rows.round(3).to_string(index=False))
