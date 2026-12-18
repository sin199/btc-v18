"""Post-score attribution. Keep time and direction fixed when swapping execution venues."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from replay5 import DAY, END, HISTORY, VENUES, dataset, inputs, price, read, save

FIELDS = ["gross","net","funding","funded"]


def cross(grid,book):
    active = grid[grid.side!=0]
    output = []
    for venue in VENUES:
        bars,slots = dataset(venue)
        long = book[(book.venue==venue)&(book.model=="Long")].set_index("t")
        assert long.status.eq("fill").all() and long.index.is_unique
        for r in active.itertuples():
            row = price(bars,slots,r.t,r.side)
            assert row["status"]=="fill"
            baseline = long.loc[r.t]
            # For opposite direction, entry and exit notional charges do not flip.
            net = r.side*baseline.net-(1-r.side)*7*(1+baseline.exit/baseline.entry)
            payment = r.side*baseline.funding
            np.testing.assert_allclose([row[k] for k in FIELDS],
                [r.side*baseline.gross,net,payment,net+payment],atol=1e-7,rtol=0)
            output.append(dict(t=r.t,source=r.venue,execution=venue,side=r.side,
                               **{k:row[k] for k in FIELDS}))
    paths = pd.DataFrame(output)
    local = paths[paths.source==paths.execution].set_index(["source","t"]).sort_index()
    expected = book[(book.model=="Signal")&(book.status=="fill")].set_index(["venue","t"]).sort_index()
    assert list(local.index)==list(expected.index)
    np.testing.assert_array_equal(local[FIELDS],expected[FIELDS])
    return paths


def decomposition(paths):
    days = (END-HISTORY)//DAY
    matrix = paths.groupby(["source","execution"])[FIELDS].mean()
    matrix["fills"] = paths.groupby(["source","execution"]).size()
    matrix["day_bp"] = matrix.funded*matrix.fills/days
    output = []
    for key in FIELDS+["day_bp"]:
        a,b = VENUES
        v = matrix[key]
        selection = ((v[b,a]-v[a,a])+(v[b,b]-v[a,b]))/2
        execution = ((v[a,b]-v[a,a])+(v[b,b]-v[b,a]))/2
        total = v[b,b]-v[a,a]
        np.testing.assert_allclose(total,selection+execution,atol=1e-8)
        output.append(dict(metric=key,difference=total,selection=selection,execution=execution))
    return matrix.reset_index(),pd.DataFrame(output)


def overlap(grid,paths):
    days = grid.pivot(index="t",columns="venue",values="side")
    np.testing.assert_array_equal(days.index,np.arange(HISTORY,END,DAY))
    a,b = days.binance,days.bybit
    days["group"] = np.select([(a==0)&(b==0),a==b,a*b<0,b==0],
                              ["neither","same","opposite","binance_only"],"bybit_only")
    days["cause"] = "na"
    for venue,other in [("binance","bybit"),("bybit","binance")]:
        opposite = grid[grid.venue==other].set_index("t").loc[days.index]
        mask = days.group.eq(venue+"_only")
        cause = np.select([opposite.trend!=days[venue],opposite.tilt==0],
                          ["different_trend","flat_rates"],"mismatch")
        days.loc[mask,"cause"] = cause[mask]
        local = paths[(paths.source==venue)&(paths.execution==venue)].set_index("t")
        days[venue+"_bp"] = local.funded.reindex(days.index,fill_value=0.)
        np.testing.assert_allclose(days[venue+"_bp"].sum(),local.funded.sum(),atol=1e-8)
    days["year"] = pd.to_datetime(days.index,unit="ms",utc=True).year
    rows = []
    for year,g in [("all",days),*days.groupby("year")]:
        for label in ["neither","opposite","same","binance_only","bybit_only"]:
            part = g[g.group==label]
            for why,s in [("all",part),*part[part.cause!="na"].groupby("cause")]:
                item = dict(year=year,group=label,cause=why,days=len(s))
                for venue in VENUES:
                    y = s.loc[s[venue]!=0,venue+"_bp"]
                    item[venue+"_trade_bp"] = y.mean()
                    item[venue+"_total_bp"] = y.sum()
                rows.append(item)
    return pd.DataFrame(rows),days.reset_index()


def sensitivity(book,days):
    common = days.loc[days.group=="same","t"]
    s = book[(book.model=="Signal")&(book.status=="fill")]
    for v in VENUES:
        cohort = s[s.period==v]
        for group,g in [("all",cohort),("same",cohort[cohort.t.isin(common)])]:
            high = g.nlargest(3,"funded")
            rest = g.drop(index=high.index)
            assert len(high)==3 and len(rest)>0
            np.testing.assert_allclose(high.funded.sum()+rest.funded.sum(),g.funded.sum())
            yield dict(venue=v,group=group,fills=len(g),net_bp=g.funded.mean(),
                       total_bp=g.funded.sum(),top3_bp=high.funded.sum(),
                       top3_dates=" ".join(pd.to_datetime(high.t,unit="ms",utc=True).dt.strftime("%Y-%m-%d")),
                       remaining_mean_bp=rest.funded.mean(),stress_bp=g.stress_funded.mean())


def review(grids,book,paths,days):
    chosen = book[(book.model=="Signal") & (book.status=="fill")].copy()
    fields = ["venue","t","trend","recent_bp","normal_bp","tilt","close"]
    chosen = chosen.merge(grids[fields],on=["venue","t"],validate="one_to_one")
    peer = paths[paths.source!=paths.execution].rename(columns={"source":"venue","funded":"peer"})
    chosen = chosen.merge(peer[["venue","t","peer"]],how="left",on=["venue","t"],validate="one_to_one")
    chosen = chosen.merge(days[["t","group"]],how="left",on="t",validate="many_to_one")
    for model in ("Reverse","Delay"):
        alt = book[book.model==model][["venue","t","funded"]].rename(columns={"funded":model})
        chosen = chosen.merge(alt,on=["venue","t"],validate="one_to_one")
    chosen = chosen.sort_values(["t","venue"])
    assert chosen.peer.isna().eq(chosen.period.eq("early")).all()
    assert chosen.side.eq(chosen.trend).all() and chosen.side.eq(chosen.tilt).all()
    group = chosen.group.map(dict(same="两所同向",opposite="两所反向",
                                  binance_only="仅币安",bybit_only="仅 Bybit"))
    dates = lambda x: pd.to_datetime(x.astype("int64"),unit="ms",utc=True).dt.strftime("%Y-%m-%d %H:%M")
    top = chosen.groupby("period").funded.rank(method="first",ascending=False)<=3
    return pd.DataFrame({"信号 UTC":dates(chosen.t),"信号与成交所":chosen.venue,
        "样本":np.where(chosen.period=="early","较早","主期"),"方向":chosen.side.map({1:"多",-1:"空"}),
        "两所信号":group.fillna("无同期对照"),"决策收盘价":chosen.close,
        "前三次平均费率基点":chosen.recent_bp,"此前90次费率中位数基点":chosen.normal_bp,
        "模拟入场 UTC":dates(chosen.entry_ms),"入场价":chosen.entry,
        "平仓 UTC":dates(chosen.exit_ms),"平仓价":chosen.exit,
        "毛基点":chosen.gross,"费滑后基点":chosen.net,"资金费基点":chosen.funding,
        "三次结算中近似估价次数":chosen.approx_count.astype(int),"净基点":chosen.funded,
        "本段前三笔盈利":np.where(top,"是","否"),"压力成本净基点":chosen.stress_funded,
        "再延迟五分钟净基点":chosen.Delay,"同日反向净基点":chosen.Reverse,
        "原方向换到另一所净基点":chosen.peer})


def run(folder,out):
    inputs()
    grids = read(folder/"decisions.csv.gz")
    book = read(folder/"trades.csv.gz")
    current = grids[grids.period!="early"]
    paths = cross(current,book[book.period!="early"])
    matrix,effects = decomposition(paths)
    counts,days = overlap(current,paths)
    table = review(grids,book,paths,days)
    out.mkdir(parents=True)
    save(pd.DataFrame(sensitivity(book,days)),out/"sensitivity.csv")
    for name,data in dict(matrix=matrix,attribution=effects,overlap=counts,paths=paths).items():
        save(data,out/(name+".csv"))
    table.to_csv(out/"review.csv",index=False,encoding="utf-8-sig",float_format="%.6f",
                 mode="x",na_rep="无同期对照")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    run(args.results,args.output)
