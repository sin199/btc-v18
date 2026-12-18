"""Render the two extreme Binance paths, in chronological five-minute candle order."""
from argparse import ArgumentParser
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.ticker import FuncFormatter, MaxNLocator
import numpy as np
import pandas as pd

from replay7 import STEP, SLOT, read, venue_data


def render(folder, output):
    root = Path("/usr/share/fonts/opentype/noto")
    regular = FontProperties(fname=root/"NotoSansCJK-Regular.ttc")
    bold = FontProperties(fname=root/"NotoSansCJK-Bold.ttc")
    ink, muted = "#172c46", "#4b6078"
    bars = venue_data("main")["bn"][0]
    b = read(folder/"trades.csv.gz")
    subset = b.query("period=='main' and venue=='bn' and delay==5")
    atr = subset[subset.rule == "atr_stop"].set_index("t")
    hold = subset[subset.rule == "hold"].set_index("t")
    delta = atr.funded-hold.funded

    fig = plt.figure(figsize=(8,9.35), facecolor="white")
    def label(x,y,s,size=10,color=muted,strong=False,align="left"):
        fig.text(x,y,s,ha=align,va="center",fontsize=size,color=color,
                 fontproperties=bold if strong else regular)

    label(.06,.957,"同一条止损规则，为何结果相反？",20,ink,True)
    label(.06,.914,"V21 第七轮    /    币安 BTCUSDT    /    从 195 笔中取净收益变化最大的正反两例")
    for row, t in enumerate((delta.idxmax(), delta.idxmin())):
        a, h = atr.loc[t], hold.loc[t]
        assert a.last_reason == "stop" and h.last_reason == "expiry"
        g = bars[(bars.t >= t+STEP) & (bars.t < t+SLOT)].reset_index(drop=True)
        assert len(g)==95 and g.o.iat[0]==a.entry and g.c.iat[-1]==h.last_price
        dt = pd.Timestamp(t,unit="ms",tz="UTC")
        hit = pd.Timestamp(g.t.iat[a.last_i],unit="ms",tz="UTC")
        side = "多单" if a.side == 1 else "空单"
        top = .841-row*.385
        color = "#007a68" if delta.at[t]>0 else "#b5442f"
        label(.06,top,f"{dt:%Y-%m-%d}    {side}   ·   {hit:%H:%M} 这根线触发止损",12,ink,True)
        label(.947,top,f"变化 {delta.at[t]:+.2f} 基点",12,color,True,"right")
        label(.06,top-.039,f"止损退出 {a.funded/100:+.2f}%      持有到期 {h.funded/100:+.2f}%      初始止损距离 {100*a.dist/a.entry:.2f}%")
        ax = fig.add_axes([.123, top-.304, .681, .228])
        x = np.arange(len(g))
        colors = np.where(g.c >= g.o, "#168176", "#bd5b45")
        ax.axvspan(a.last_i+.5,94.55,color="#f1f5fa",zorder=0)
        ax.vlines(x,g.l,g.h,color=colors,lw=.8)
        ax.vlines(x,g.o,g.c,color=colors,lw=2.7)
        ax.scatter(a.last_i,a.last_price,color="#b74519",edgecolors="white",s=55,zorder=6)
        for price, name, hue in [(a.entry,"入场",ink),(a.last_price,"止损","#b74519"),
                                 (h.last_price,"到期","#28619f")]:
            ax.axhline(price,ls=(0,(4,3)),lw=1,color=hue)
            ax.text(1.02,price,f"{name}\n{price:,.2f}",va="center",color=hue,
                    transform=ax.get_yaxis_transform(),fontproperties=bold,fontsize=9)
        ax.set_xlim(-1.6,94.8)
        ax.margins(y=.10)
        ax.yaxis.set_major_locator(MaxNLocator(5))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v,pos:f"{v:,.0f}"))
        marks = [0,23,47,71,94]
        ax.set_xticks(marks, [pd.Timestamp(g.t.iat[k],unit="ms",tz="UTC").strftime("%H:%M") for k in marks])
        ax.tick_params(length=0,labelsize=9,colors=muted,pad=5)
        ax.set_axisbelow(True)
        ax.grid(axis="y",color="#dde5ee",lw=.6)
        for spine in ax.spines.values():
            spine.set_visible(False)
    label(.06,.082,"横轴为五分钟线起始时间（UTC），纵轴为 USDT。圆点标记模拟止损价，灰底为后续走势。",9)
    label(.06,.052,"初始止损距离为两倍小时 ATR。收益含费滑及持仓期间的资金费。极端案例只用于解释机制。",9)
    fig.savefig(output,dpi=175)
    plt.close(fig)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    cli.add_argument("output",type=Path)
    a = cli.parse_args()
    render(a.folder,a.output)
