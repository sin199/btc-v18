"""Registered direction, trading-cost and like-for-like selection comparisons."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from replay5 import DAY, MODELS, PERIODS, VENUES, read, save


def stats(rows):
    fills = rows[rows.status=="fill"]
    assert np.isfinite(fills[["gross","net","funding","funded","stress_funded"]]).all().all()
    misses = (rows.status=="missing").sum()
    values = fills.funded
    pnl = np.sort(values.to_numpy())
    cumulative = np.r_[0.,values.cumsum()]
    wins,losses = values[values>0],values[values<0]
    return dict(days=len(rows),fills=len(fills),missing=misses,skips=(rows.status=="skip").sum(),
        direction_rate=(fills.gross>0).mean(),gross=fills.gross.mean(),net=fills.net.mean(),
        funding=fills.funding.mean(),trade_bp=values.mean(),median_bp=values.median(),
        day_bp=values.sum()/(len(rows)-misses) if len(rows)>misses else np.nan,
        win_rate=(values>0).mean(),payoff=-wins.mean()/losses.mean() if len(losses) else np.nan,
        tail5=pnl[:(len(pnl)+19)//20].mean() if len(pnl) else np.nan,
        drawdown=np.max(np.maximum.accumulate(cumulative)-cumulative),
        ex_top3=pnl[:-3].mean() if len(pnl)>3 else np.nan,stress_bp=fills.stress_funded.mean(),
        approximate_settlements=fills.approx_count.sum())


def paired(signal,trend):
    """Use fixed sampling fractions within calendar quarter and eligible trend side."""
    assert signal.index.equals(trend.index)
    common = ~signal.status.eq("missing") & ~trend.status.eq("missing")
    pool = trend[common & trend.status.eq("fill")].copy()
    kept = signal.status.eq("fill")
    assert not (kept & common & ~trend.status.eq("fill")).any()
    pool["take"] = kept.loc[pool.index]
    chosen = pool.index[pool["take"]]
    np.testing.assert_array_equal(signal.loc[chosen,"funded"],pool.loc[chosen,"funded"])
    t = pd.to_datetime(pool.index,unit="ms",utc=True)
    pool["quarter"] = t.strftime("%Y")+"-Q"+t.quarter.astype(str)
    cell = pool.groupby(["quarter","side"])
    cells = cell.agg(eligible=("take","size"),selected=("take","sum"),mean_bp=("funded","mean"),
                     gross_bp=("gross","mean"),funding_bp=("funding","mean")).reset_index()
    cells["probability"] = cells.selected/cells.eligible
    cells["expected"] = cells.selected*cells.mean_bp
    prob = cell["take"].transform("mean").reindex(signal.index,fill_value=0.)
    daily = pd.DataFrame(dict(taken=kept,common=common,probability=prob))
    daily["pnl"] = signal.funded.mask(signal.status.eq("skip"),0.)
    daily["expected"] = (trend.funded.fillna(0)*prob).where(common)
    daily["gap"] = daily.pnl.where(common)-daily.expected
    np.testing.assert_allclose(daily.expected.sum(),cells.expected.sum(),atol=1e-8)
    for key in ("gross","funding","net"):
        actual = signal[key].where(kept,0.)
        control = trend[key].where(trend.status=="fill",0.)
        daily[key+"_gap"] = (actual-prob*control).where(common)
    np.testing.assert_allclose(daily.net_gap+daily.funding_gap,daily.gap,atol=1e-8)
    def per_trade(v):
        return v.sum()/len(chosen) if len(chosen) else np.nan
    effect = dict(common=common.sum(),matched=len(chosen),eligible=len(pool),
                  random_trade_bp=per_trade(daily.expected),gap_trade_bp=per_trade(daily.gap),
                  random_day_bp=daily.expected.mean(),gap_day_bp=daily.gap.mean(),
                  gross_gap_day_bp=daily.gross_gap.mean(),funding_gap_day_bp=daily.funding_gap.mean(),
                  cost_gap_day_bp=(daily.net_gap-daily.gross_gap).mean())
    return cells,daily,effect


def bootstrap(daily):
    """Draw identical dates in the two main venues, without pooling their returns."""
    n = len(daily)
    starts = np.random.default_rng(2105).integers(n,size=(10000,(n+27)//28))
    # Explicitly draw the dates in small batches. The audit uses a separate sum algorithm.
    def samples(series):
        a = series.fillna(0).to_numpy(float)
        result = []
        for block in np.array_split(starts,50):
            dates = (block[:,:,None]+np.arange(28))%n
            result.append(a[dates.reshape(len(block),-1)[:,:n]].sum(axis=1))
        return np.concatenate(result)
    for key,x,y in (("trade_bp",daily.pnl,daily.taken),("gap_day_bp",daily.gap,daily.common)):
        den = samples(y)
        valid = den>0
        values = samples(x)[valid]/den[valid]
        lo,hi = np.quantile(values,[.00625,.99375]) if len(values) else (np.nan,np.nan)
        yield dict(metric=key,estimate=x.sum()/y.sum() if y.sum() else np.nan,
                   lo=lo,hi=hi,valid=valid.sum())


def decision(summary,tests):
    s = summary.set_index(["period","model"])
    flags = dict(early=s.loc[("early","Signal"),"trade_bp"]>0)
    for p in VENUES:
        r = s.loc[(p,"Signal")]
        delay = s.loc[(p,"Delay")]
        z = tests[tests.period==p]
        assert set(z.metric)=={"trade_bp","gap_day_bp"} and len(z)==2
        checks = dict(lower_bounds=(z.lo>0).all(),valid=z.valid.min()>=9900,
                      enough=r.fills>=100,complete=r.missing==0,ex_top3=r.ex_top3>0,
                      stress=r.stress_bp>0,delay=delay.trade_bp>0 and delay.missing==0)
        flags.update({p+"_"+k:v for k,v in checks.items()})
    return pd.DataFrame([dict(**flags,candidate=all(flags.values()))])


def calculate(book):
    summaries,details,effects,tests,groups,dates = [],[],[],[],[],[]
    assert set(book.period)==set(PERIODS)
    for p,(lo,hi) in PERIODS.items():
        data = book[book.period==p].sort_values("t").set_index("t")
        assert set(data.model)==set(MODELS) and set(data.status)<={"skip","missing","fill"}
        for m in MODELS:
            rows = data[data.model==m]
            np.testing.assert_array_equal(rows.index,np.arange(lo,hi,DAY))
            summaries.append(dict(period=p,model=m,**stats(rows)))
            if m=="Signal":
                for year,part in rows.groupby(pd.to_datetime(rows.index,unit="ms",utc=True).year):
                    details.append(dict(period=p,by="year",group=year,**stats(part)))
                for side in (-1,1):
                    details.append(dict(period=p,by="side",group=side,**stats(rows[rows.side==side])))
        cells,daily,effect = paired(data[data.model=="Signal"],data[data.model=="Trend"])
        groups.append(cells.assign(period=p))
        dates.append(daily.reset_index().assign(period=p))
        effects.append(dict(period=p,**effect))
        if p in VENUES:
            tests.extend(dict(period=p,**row) for row in bootstrap(daily))
    summary,intervals = pd.DataFrame(summaries),pd.DataFrame(tests)
    return dict(summary=summary,details=pd.DataFrame(details),effects=pd.DataFrame(effects),
                cells=pd.concat(groups),daily=pd.concat(dates),intervals=intervals,
                verdict=decision(summary,intervals))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    folder = cli.parse_args().results
    if not __debug__:
        raise RuntimeError("Enable assertions")
    tables = calculate(read(folder/"trades.csv.gz"))
    for key,table in tables.items():
        save(table,folder/(key+".csv"))
    print(tables["intervals"].to_string(index=False))
    print(tables["verdict"].to_string(index=False))
