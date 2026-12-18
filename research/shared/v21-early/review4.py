"""One row per full Early exit. Pair controls by venue and signal close, never local i."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

KEY = ["venue", "t"]
STEP = 300_000
PERIODS = {"fresh": "新增复核段", "early": "较早段", "history": "历史段", "transfer": "跨所段"}
REASONS = {"initial": "初始止损", "breakeven": "保本线", "trail": "跟踪止损", "expiry": "到期"}
MARKS = {"none": "未跨结算点", "missing": "缺失", "reported": "交易所标记价",
         "mark_close": "标记价收盘估算", "perp_close": "永续收盘估算"}
MODELS = {"Hold": "持有到期", "Stop": "仅初始止损", "Half": "分批止盈",
          "Delay": "额外延迟五分钟", "Late": "等待确认", "Team": "第三轮原规则",
          "GateRun": "原资格直接跟踪"}


def utc(series, precise=False):
    value = pd.to_datetime(series.astype("Int64"), unit="ms", utc=True)
    if precise:
        return value.dt.strftime("%Y-%m-%d %H:%M:%S.%f").str[:-3]
    return value.dt.strftime("%Y-%m-%d %H:%M")


def controls(out, trades, early):
    for model, label in MODELS.items():
        alt = trades[trades.model == model].loc[early.index]
        assert alt.index.equals(early.index) and alt.status.isin(["fill","missing","skip"]).all()
        filled = alt.status.eq("fill")
        assert alt.side[filled].eq(early.side[filled]).all()
        if model in ("Hold", "Stop", "Half", "GateRun"):
            assert alt.entry_ms[filled].eq(early.entry_ms[filled]).all()
            assert alt.entry[filled].eq(early.entry[filled]).all()
        if model == "Delay":
            assert alt.entry_ms[filled].eq(early.entry_ms[filled] + STEP).all()
        status = alt.status.map({"fill":"成交", "missing":"无法成交", "skip":"放弃"})
        out[model+" "+label] = status
        if model in ("Delay", "Late"):
            out[model+" 入场 UTC"] = utc(alt.entry_ms).mask(~filled, status)
            out[model+" 入场价"] = alt.entry.map("{:.2f}".format, na_action="ignore").mask(~filled, status)
        for key, metric in [("net","费滑后基点"), ("funded","含资金费净基点")]:
            # A skipped opportunity has no trade P&L. An unknown funding rate stays unknown.
            out[model+" "+metric] = alt[key].map("{:.4f}".format, na_action="ignore").mask(~filled, status)


def build(folder):
    def read(name):
        df = pd.read_csv(folder/(name+".csv.gz"))
        return df.set_index(KEY)

    trades = read("trades")
    assert not trades.reset_index().duplicated(KEY+["model"]).any()
    early = trades.query("model=='Early' and status=='fill'").sort_index(level=["t","venue"])
    key = early.index
    grid = read("decisions").loc[key]
    assert grid.index.equals(key) and grid.selected.eq(early.side).all()
    assert early.side.eq(early.gate_side).all() and early.side.isin([-1,1]).all()
    assert early.entry_ms.eq(key.get_level_values("t")+STEP).all()
    np.testing.assert_allclose(early.target, early.entry+2*early.side*early.distance, rtol=0, atol=1e-7)
    np.testing.assert_allclose(early.funded, early.net+early.funding, rtol=0, atol=1e-7, equal_nan=True)

    legs = read("legs").query("model=='Early'")
    assert len(legs)==len(key) and legs.index.is_unique and legs.weight.eq(1).all()
    leg = legs.loc[key]
    assert leg.reason.eq(early.reason).all() and leg.exit_end_ms.eq(early.exit_end_ms).all()
    assert leg["at"].isin(["intrabar","open","close"]).all()
    assert (leg.exit_end_ms-leg.exit_ms).eq(leg["at"].eq("intrabar")*(STEP-1)).all()
    np.testing.assert_allclose(leg.price, early.avg_exit, rtol=0, atol=1e-7)
    updates = read("moves").query("model=='Early'").sort_values("j")
    assert updates.index.isin(key).all()
    if len(updates):
        bounds = early.loc[updates.index]
        assert (updates.j.to_numpy()>bounds.start.to_numpy()).all()
        assert (updates.j.to_numpy()<=leg.loc[updates.index,"j"].to_numpy()).all()
    groups = updates.groupby(level=KEY)
    count = groups.size().reindex(key,fill_value=0)
    assert count.eq(early.moves).all()
    protection = groups.stop.last().reindex(key).fillna(early.initial)

    out = pd.DataFrame(index=key)
    out["交易所"] = key.to_frame(index=True).venue.map({"bn":"币安","okx":"OKX"})
    out["分段"] = early.period.map(PERIODS)
    out["信号 UTC"] = utc(key.to_frame(index=True).t)
    out["行情"] = early.regime.map({"trend":"趋势","range":"震荡","expansion":"爆发"})
    out["方向"] = early.side.map({1:"多",-1:"空"})
    out["信号收盘价"] = grid.close
    out["入场 UTC"] = utc(early.entry_ms)
    out["参考入场价 USDT"] = early.entry
    out["初始止损"] = early.initial
    out["风险距离 R"] = early.distance
    out["2R 收盘跟踪启动价（非挂单）"] = early.target
    out["保本参考价"] = early.be
    out["生效移损次数"] = count
    out["最终有效止损"] = protection
    out["平仓最早 UTC"] = utc(leg.exit_ms, True)
    out["平仓最晚 UTC"] = utc(leg.exit_end_ms, True)
    out["成交时点"] = leg["at"].map({"open":"开盘","close":"收盘","intrabar":"五分钟内"})
    out["平仓价 USDT"] = leg.price
    out["平仓原因"] = leg.reason.map(REASONS)
    out["Early 毛基点"] = early.gross
    out["Early 费滑后基点"] = early.net
    out["资金费计价依据"] = leg.mark_source.map(MARKS)
    out["Early 资金费基点"] = early.funding
    out["Early 含资金费净基点"] = early.funded
    controls(out,trades,early)
    assert len(out)==len(key)
    return out


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    build(args.results).to_csv(args.output,index=False,encoding="utf-8-sig",mode="x",
                               float_format="%.4f",na_rep="未知")
