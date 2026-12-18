"""Chart historical dependence on a few trades. No changes to the score."""
from argparse import ArgumentParser
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.ticker import StrMethodFormatter
import numpy as np
import pandas as pd

from replay5 import DAY, END, HISTORY, VENUES, read


def render(folder,out):
    data = read(folder/"trades.csv.gz")
    data = data[(data.model=="Signal")&(data.period!="early")]
    plt.rcParams.update({"font.family":"Noto Sans CJK JP","axes.unicode_minus":False,
                  "axes.spines.top":False,"axes.spines.right":False,
                  "axes.spines.left":False,"axes.spines.bottom":False})
    ink,gray,green,amber,blue = "#112C43","#4A6072","#007668","#AB4F14","#265DA0"
    fig = plt.figure(figsize=(8.6,8.6),facecolor="white")
    fig.text(.05,.945,"去掉最盈利的三笔后，两所累计收益都为负",fontsize=18,weight="bold",color=ink)
    fig.text(.05,.907,"BTCUSDT 永续  /  2022-01-01 至 2026-12-15  /  每笔固定名义金额",fontsize=11,color=gray)
    dates = pd.to_datetime(np.arange(HISTORY,END,DAY),unit="ms")
    for i,venue in enumerate(VENUES):
        g = data[data.period==venue].set_index("t").sort_index()
        np.testing.assert_array_equal(g.index,np.arange(HISTORY,END,DAY))
        assert not (g.status=="missing").any()
        trades = g[g.status=="fill"]
        top = trades.funded.nlargest(3).index
        x = g.funded.fillna(0)
        full = x.cumsum()
        capped = x.mask(x.index.isin(top),0.).cumsum()
        y = .845-.394*i
        fig.text(.05,y,["币安","Bybit"][i],color=ink,weight="bold",fontsize=15)
        fig.text(.19,y,f"{len(trades)} 笔",color=gray,fontsize=11)
        fig.text(.405,y,f"全样本 {full.iloc[-1]:+,.0f} 基点",color=blue,fontsize=11)
        fig.text(.685,y,f"去三笔 {capped.iloc[-1]:+,.0f} 基点",color=amber,fontsize=11)
        ax = fig.add_axes([.14,y-.302,.813,.263])
        ax.set_axisbelow(True)
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        ax.grid(axis="y",color="#DFE7EF",linewidth=.8)
        ax.axhline(0,color="#8898A5",lw=1)
        ax.tick_params(length=0,pad=7,labelcolor=gray,labelsize=10)
        ax.step(dates,full,where="post",color=blue,lw=2)
        ax.step(dates,capped,where="post",color=amber,ls="--",lw=1.9)
        ax.scatter(pd.to_datetime(top,unit="ms"),full.loc[top],color=green,edgecolor="white",
                   zorder=5,s=70,linewidth=1.5)
        ax.set_xticks(pd.to_datetime([f"{y}-01-01" for y in range(2022,2027)]),range(2022,2027))
        ax.set_xlim(dates[0],dates[-1]+pd.Timedelta("10d"))
        ax.set_ylim(-4950,3600)
    fig.text(.05,.061,"绿色圆点为各所净盈利最高的三笔。虚线将这三笔事后记零，其余交易不变。",color=gray,fontsize=10.5)
    fig.text(.05,.028,"按信号日累计已平仓净基点，含费滑和估算资金费。该图用于检验收益集中度。",color=gray,fontsize=10.5)
    fig.savefig(out,dpi=155)
    plt.close(fig)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    render(args.results,args.output)
