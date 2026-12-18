"""Pair venue executions by signal boundary and horizon for a Chinese CSV review."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

HOUR = 3_600_000
PERIOD = {"early": "新增较早段", "main": "主段"}
WINDOW = {"open": "08、16 时起 8 小时", "other": "零点起 8 小时", "day": "零点起 24 小时"}
GROUP = {"agree": "双所同向", "split": "同趋势费率反向", "flat": "同趋势一所费率持平",
         "different": "趋势不同仅一所发信"}
DIRECTION = {1: "多", -1: "空"}
STATUS = {"fill": "成交", "missing": "缺测"}


def utc(ms):
    return pd.to_datetime(ms, unit="ms", utc=True).dt.strftime("%Y-%m-%d %H:%M")


def add_venue(out, grid, rows, venue, name):
    # grid is the unique decision table expanded to one row per requested horizon.
    match = rows[rows.venue==venue].set_index(["t","hours"],verify_integrity=True)
    assert len(match)==len(grid)
    trades = match.loc[grid.index]
    assert trades.index.equals(grid.index)
    for field in ("period","group","side","consensus","window"):
        assert trades[field].eq(grid[field]).all()
    fill = trades.status.eq("fill")
    assert trades.status.isin(STATUS).all()
    assert trades.entry_ms[fill].eq(grid.t[fill]+300_000).all()
    assert trades.exit_ms[fill].eq(grid.t[fill]+grid.hours[fill]*HOUR).all()
    np.testing.assert_allclose(trades.net[fill]+trades.funding[fill],
                               trades.funded[fill],rtol=0,atol=1e-7,equal_nan=True)
    np.testing.assert_allclose(trades.stress[fill]+trades.funding[fill],
                               trades.stress_funded[fill],rtol=0,atol=1e-7,equal_nan=True)

    prefix = name+" "
    out[prefix+"趋势"] = grid[venue+"_trend"].map({**DIRECTION, 0:"无趋势"})
    out[prefix+"近三次费率均值（基点）"] = grid[venue+"_recent_bp"]
    out[prefix+"此前90次费率中位数（基点）"] = grid[venue+"_normal_bp"]
    out[prefix+"费率支持方向"] = grid[venue+"_tilt"].map({**DIRECTION, 0:"持平"})
    out[prefix+"单所信号"] = grid[venue+"_side"].map({**DIRECTION, 0:"未发信"})
    out[prefix+"模拟状态"] = trades.status.map(STATUS)
    out[prefix+"入场价 USDT"] = trades.entry.where(fill)
    out[prefix+"平仓价 USDT"] = trades.exit.where(fill)
    out[prefix+"毛基点"] = trades.gross.where(fill)
    out[prefix+"费滑后基点"] = trades.net.where(fill)
    out[prefix+"资金费基点"] = trades.funding.where(fill)
    out[prefix+"含资金费净基点"] = trades.funded.where(fill)
    large = trades.funded.le(-100).map({True:"是",False:"否"})
    out[prefix+"净亏至少1%"] = large.where(fill & trades.funded.notna())
    out[prefix+"高成本含资金费净基点"] = trades.stress_funded.where(fill)
    out[prefix+"延迟状态"] = trades.delay_status.map(STATUS)
    out[prefix+"延迟含资金费净基点"] = trades.delay_funded.where(trades.delay_status.eq("fill"))
    out[prefix+"资金费近似次数"] = trades.approx_count.where(fill).astype("Int64")
    out[prefix+"资金费缺测次数"] = trades.missing_count.where(fill).astype("Int64")


def build(folder):
    decisions = pd.read_csv(folder/"decisions.csv.gz",float_precision="round_trip")
    trades = pd.read_csv(folder/"trades.csv.gz",float_precision="round_trip")
    if not __debug__:
        raise RuntimeError("Keep assertions enabled")
    assert decisions.t.is_unique and decisions.period.isin(PERIOD).all()
    assert decisions.group.isin([*GROUP,"neither","opposite"]).all()
    keep = decisions.group.isin(GROUP)
    assert decisions.side.ne(0).eq(keep).all()
    assert decisions.consensus.eq(decisions.side.where(decisions.group.eq("agree"),0)).all()
    active = decisions[keep]
    midnight = active[active.t.mod(24*HOUR)==0]
    grid = pd.concat([active.assign(hours=8),midnight.assign(hours=24)],ignore_index=True)
    grid["window"] = np.where(grid.hours==24,"day",np.where(grid.t.mod(24*HOUR)==0,"other","open"))
    grid = grid.set_index(["t","hours"],drop=False,verify_integrity=True).sort_index()
    rows = trades[trades.group.isin(GROUP)]
    assert len(rows)==2*len(grid) and rows.venue.isin(["bn","by"]).all()
    assert not trades.loc[~trades.group.isin(GROUP),"side"].ne(0).any()

    out = pd.DataFrame(index=grid.index)
    out["样本分段"] = grid.period.map(PERIOD)
    out["持仓窗口"] = grid.window.map(WINDOW)
    out["决策 UTC"] = utc(grid.t)
    out["计划入场 UTC"] = utc(grid.t+300_000)
    out["延迟入场 UTC"] = utc(grid.t+600_000)
    out["到期 UTC"] = utc(grid.t+grid.hours*HOUR)
    out["分类"] = grid.group.map(GROUP)
    out["观察方向"] = grid.side.map(DIRECTION)
    out["唯一候选 agree"] = grid.group.eq("agree").map({True:"是",False:"否"})
    for venue,name in [("bn","币安"),("by","Bybit")]:
        add_venue(out,grid,rows,venue,name)
    return out


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--results",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    build(args.results).to_csv(args.output,index=False,mode="x",encoding="utf-8-sig",
                               float_format="%.8f",na_rep="缺测")
