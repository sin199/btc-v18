"""Post-score episode sensitivity and readable main-window ledger."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from replay8 import STEP, SLOT, read, save
from score8 import KEY, STRATA, mark, cells, standardized


def utc(x):
    return pd.to_datetime(x, unit="ms", utc=True).dt.strftime("%Y-%m-%d %H:%M")


def with_history(block):
    b = mark(block)
    # The prior count ignores this trade and every later one, including its eventual P&L.
    b["prior"] = b.groupby("episode").chosen.cumsum()-b.chosen.astype(int)
    np.testing.assert_array_equal(b["first"], b.chosen & (b.prior==0))
    return b


def diagnose(g):
    b = g[g.status=="fill"]
    a = b[b.chosen]
    other = b[~b.chosen]
    total = a.groupby("episode").funded.agg(["size","sum","mean"])
    total = total.sort_values("sum",ascending=False,kind="stable")
    def without(n):
        survivors = total.iloc[n:]
        if len(survivors):
            return survivors["sum"].sum()/survivors["size"].sum()
        return np.nan
    matched = standardized(cells(b,STRATA)) if len(b) else dict(matched=0,adjusted=np.nan)
    return dict(n=len(a), segments=len(total), positive=(total["sum"]>0).sum(),
                net=a.funded.mean(), total=a.funded.sum(), stress=a.stress_funded.mean(),
                equal_weight=total["mean"].mean(), ex1=without(1), ex2=without(2),
                other_n=len(other), other=other.funded.mean(),
                missing=len(g)-len(b), supported=matched["matched"], adjusted=matched["adjusted"])


def year_or_episode(g, key):
    for k, frame in g.groupby(key):
        chosen = frame[frame.chosen & frame.status.eq("fill")]
        if not len(chosen):
            continue
        first = chosen[chosen.prior==0].funded
        later = chosen[chosen.prior>0].funded
        yield {key:k, "n":len(chosen), "total":chosen.funded.sum(), "net":chosen.funded.mean(),
               "first_n":len(first), "first_sum":first.sum(), "first_mean":first.mean(),
               "later_n":len(later), "later_sum":later.sum(), "later_mean":later.mean()}


def chinese(block):
    b = with_history(block[block.rule=="base"])
    b = b[b.chosen].set_index("t",drop=False)
    assert b.status.eq("fill").all()
    info = pd.DataFrame({
        "决策UTC":utc(b.t), "交易所":b.venue.map({"bn":"币安","by":"Bybit"}),
        "方向":b.side.map({1:"多",-1:"空"}), "趋势段起点UTC":utc(b.episode),
        "段内第几次主时段入选":b.prior+1, "双所平均ADX":b.adx,
        "基准入场UTC":utc(b.t+STEP), "基准入场价":b.entry,
        "到期UTC":utc(b.t+SLOT), "到期价":b.exit,
        "基准净基点":b.funded, "资金费基点":b.funding, "压力净基点":b.stress_funded
    })
    for rule, name in [("delay","延迟"), ("pull","回踩"), ("break","突破"),
                       ("invalid","结构失效"), ("reversal","盈利后逆转"), ("both","先到退出")]:
        z = block[(block.rule==rule) & block.chosen].set_index("t",drop=False).loc[b.index]
        assert not z.status.eq("missing").any()
        if rule in ("pull","break"):
            info[name+"入场UTC"] = utc(z.t+STEP*z.entry_i).where(z.status=="fill","跳过")
            info[name+"入场价"] = z.entry
        if rule in ("invalid","reversal","both"):
            info[name+"平仓UTC"] = utc(z.t+STEP*z.exit_i).where(z.reason!="expiry","到期")
            info[name+"平仓价"] = z.exit
        info[name+"净基点"] = z.funded
    return info.reset_index(drop=True).round(4)


def run(folder):
    ledger = read(folder/"ledger.csv.gz")
    detail, years, segments, readable = [], [], [], []
    for key, block in ledger.groupby(KEY):
        tag = dict(zip(KEY,key,strict=True))
        group = with_history(block[block.rule=="base"])
        for label, g in [("all",group), ("first",group[group.prior==0]), ("later",group[group.prior>0])]:
            detail.append(dict(**tag, stage=label, **diagnose(g)))
        years.extend(tag | row for row in year_or_episode(group,"year"))
        segments.extend(tag | row for row in year_or_episode(group,"episode"))
        if tag["period"]=="main" and tag["window"]=="open":
            readable.append(chinese(block))
    for name, rows in (("concentration",detail),("years",years),("runs",segments)):
        save(pd.DataFrame(rows),folder/(name+".csv"))
    df = pd.concat(readable,ignore_index=True).sort_values(["决策UTC","交易所"])
    assert len(df)==390 and not df.duplicated(["决策UTC","交易所"]).any()
    df.to_csv(folder/"review.csv",index=False,encoding="utf-8-sig",mode="x")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    run(cli.parse_args().folder)
