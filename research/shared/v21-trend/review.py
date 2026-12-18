"""One row per actual V16 signal with matched alternative exits, in chronological order."""
from argparse import ArgumentParser
from pathlib import Path
import pandas as pd

HERE = Path(__file__).resolve().parent


def build(path):
    trades = pd.read_csv(path/"trades.csv")
    signals = pd.read_csv(path/"signals.csv").query("model=='Trend'").set_index("t")
    changes = pd.read_csv(path/"stops.csv").query("model=='Trend'").groupby("t").size()
    x = trades.query("method=='Trend'").set_index("t").sort_index()
    assert x.index.is_unique and set(x.index)==set(signals.index)
    def date(ms):
        return pd.to_datetime(pd.Index(ms),unit="ms",utc=True).strftime("%Y-%m-%d %H:%M")
    out = pd.DataFrame(index=x.index)
    out["分段"] = x["sample"].map({"history":"较早四年","reference":"原参考年"})
    out["信号 UTC"] = date(x.index)
    out["方向"] = x.s.map({1:"多",-1:"空"})
    out["触发"] = x.trigger.map({"break":"突破","retest":"回测均线"})
    out["信号价"] = signals.price
    out["入场 UTC"] = date(x.entry_ms)
    out["入场价"] = x.entry
    out["持有上限天数"] = signals.days
    out["初始止损"] = signals.initial
    out["移损次数"] = changes.reindex(x.index,fill_value=0)
    out["退出前止损"] = signals.stop
    out["退出信号 UTC"] = date(signals.loc[x.index,"end"])
    out["退出原因"] = x.reason.map({"stop":"收盘触跟踪线","weak":"ADX 低于 20",
                                "ema":"穿越 EMA20","due":"到期"})
    out["退出 UTC"] = date(x.exit_ms)
    out["退出价"] = x.exit_price
    out["毛基点"] = x.gross
    out["费滑基点"] = x.net-x.gross
    out["资金费基点"] = x.funding
    out["资金费估价次数"] = x.proxy_slots
    out["趋势净基点"] = x.funded
    for key,name in [("Hold","一小时到期"),("Stop","一小时初始止损"),("Runner","一小时移动锁盈"),("Delay","延迟趋势")]:
        alt = trades[trades.method==key].set_index("t")
        assert set(alt.index)==set(x.index)
        out[name+"净基点"] = alt.funded
    assert len(out)==160 and not out.isna().any().any()
    return out


if __name__=="__main__":
    cli = ArgumentParser()
    cli.add_argument("--results",type=Path,default=HERE/"results")
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    build(args.results).to_csv(args.output,index=False,encoding="utf-8-sig",mode="x",float_format="%.4f")
