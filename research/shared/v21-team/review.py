"""One chronological row per Team fill, paired with its exact Wait opportunity."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

KEY = ["venue", "i", "t"]


def utc(times):
    return pd.to_datetime(times, unit="ms", utc=True).dt.strftime("%Y-%m-%d %H:%M")


def exit_time(legs):
    delta = legs.exit_end_ms - legs.exit_ms
    assert delta.eq(legs["at"].eq("intrabar").astype(int)*299999).all()
    return utc(legs.exit_ms) + legs["at"].map(
        {"open": " 开盘", "close": " 收盘", "intrabar": " 起5分钟内"})


def build(folder):
    def read(name):
        table = pd.read_csv(folder/(name+".csv.gz"))
        return table.set_index(KEY)

    trades = read("trades")
    team = trades.query("model=='Team' and status=='fill'").sort_index(level=["t", "venue"])
    assert team.index.is_unique
    key = team.index
    decision = read("decisions").loc[key]
    wait = trades.query("model=='Wait'").loc[key]
    assert wait.index.equals(key) and wait.status.isin(["fill", "missing"]).all()
    valid = wait.status.eq("fill")
    assert wait.side.eq(team.side).all()
    assert wait.entry_ms[valid].eq(team.entry_ms[valid]).all()
    assert wait.entry[valid].eq(team.entry[valid]).all()

    legs = read("legs").query("model=='Team'").sort_values("leg")
    partial = legs[legs.reason=="target"].reindex(key)
    last = legs[~legs.index.duplicated(keep="last")].loc[key]
    assert len(legs)==len(team)+team.half.sum()
    assert partial.price.notna().eq(team.half.astype(bool)).all()
    assert last.reason.eq(team.reason).all() and last.exit_end_ms.eq(team.exit_end_ms).all()
    np.testing.assert_allclose((last.price+partial.price.fillna(last.price))/2, team.avg_exit)
    moves = read("moves").query("model=='Team'").sort_values("j").groupby(level=KEY)
    count = moves.size().reindex(key,fill_value=0)
    assert count.eq(team.moves).all()
    protection = moves.stop.last().reindex(key).fillna(team.initial)

    out = pd.DataFrame(index=key)
    out["交易所"] = pd.Series(key.get_level_values("venue"),index=key).map({"bn":"币安","okx":"OKX"})
    out["信号 UTC"] = utc(pd.Series(key.get_level_values("t"),index=key))
    out["状态"] = team.regime.map({"trend":"趋势","range":"震荡","expansion":"爆发"})
    out["方向"] = team.side.map({1:"多",-1:"空"})
    out["入场原因"] = decision.entry_reason.map({"breakout":"突破确认","retest":"回踩确认",
                                            "reclaim":"假突破收回","reversal":"反转确认"})
    out["入场 UTC"] = utc(team.entry_ms)
    out["入场价 USDT"] = team.entry
    out["初始止损"] = team.initial
    out["首个止盈目标"] = team.target
    out["止盈半仓 UTC"] = exit_time(partial.loc[partial.price.notna()])
    out["半仓退出价"] = partial.price
    out["移损次数"] = count
    out["最后保护价"] = protection
    out["最终退出 UTC"] = exit_time(last)
    out["退出原因"] = last.reason.map({"initial":"初始止损","breakeven":"保本线",
                                    "trail":"跟踪止损","expiry":"到期"})
    out["最终退出价"] = last.price
    out["Team 费滑后基点"] = team.net
    out["Team 含资金费基点"] = team.funded
    out["Wait 到期 UTC"] = utc(out.index.to_frame(index=True).t + 4*3600000)
    out["Wait 到期价"] = wait.avg_exit
    out["Wait 费滑后基点"] = wait.net
    out["Wait 含资金费基点"] = wait.funded
    out["Wait 状态"] = np.where(valid, "到期", "无法成交")
    assert len(out)==len(team) and out["最终退出 UTC"].notna().all()
    return out


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    build(args.results).to_csv(args.output,index=False,encoding="utf-8-sig",mode="x",float_format="%.4f")
