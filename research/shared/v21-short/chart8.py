"""Draw all main-window Binance short episodes, in time order."""
from argparse import ArgumentParser
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
import numpy as np
import pandas as pd


def render(folder, out):
    runs = pd.read_csv(folder/"runs.csv")
    g = runs.query("period=='main' & venue=='bn' & window=='open' & side==-1").sort_values("episode")
    assert len(g)==32 and g.n.sum()==90 and g.first_n.eq(1).all()
    top = g.nlargest(2,"total")
    rest = g.drop(top.index)
    root = Path("/usr/share/fonts/opentype/noto")
    fonts = [FontProperties(fname=root/("NotoSansCJK-"+w+".ttc")) for w in ("Regular","Bold")]
    ink, slate = "#112c44","#50667a"
    green, rust = "#007566","#b8442f"
    fig = plt.figure(figsize=(9.5,12.8),facecolor="white")
    ax = fig.add_axes([0,0,1,1])
    ax.set_xlim(0,100)
    ax.set_ylim(0,100)
    ax.set_axis_off()
    def label(x,y,msg,size=10,color=ink,bold=False,align="left"):
        ax.text(x,y,msg,ha=align,va="center",fontsize=size,color=color,fontproperties=fonts[int(bold)])
    def number(x,y,n,strong=False):
        label(x,y,f"{n:+,.1f}".replace("-","−"),10, (green if n>0 else rust) if strong else ink,
              strong,"right")
    label(4,97,"V21    /    第八轮      •      币安 BTCUSDT 永续      •      2022 年至 2026 年 12 月 15 日",10,slate)
    label(4,93.5,"90 笔空单的收益集中在两段下跌中",20,ink,True)
    label(4,90.1,"按趋势开始时间排列。每段包含一次或多次入选，后续合计只统计第一笔之后的交易。",10.6,slate)
    for x,title,value,color in [(4,"盈利段数 / 全部段数",f"{(g.total>0).sum()} / {len(g)}",ink),
            (36,"全部交易每笔净基点",f"{g.total.sum()/g.n.sum():+.2f}",green),
            (68,"去掉最佳两段后每笔净基点",f"{rest.total.sum()/rest.n.sum():+.2f}".replace("-","−"),rust)]:
        label(x,86.4,title,10,slate)
        label(x,83.5,value,16,color,True)
    ax.hlines([81.4,77.8],4,96,lw=.85,color="#9ab1bc")
    for x,name in [(4,"段起点 UTC"),(23,"笔数"),(35,"首笔"),(48,"后续合计"),(61,"全段合计")]:
        label(x,79.6,name,10,slate,True,"left" if x==4 else "right")
    label(66,79.6,"全段净基点",10,slate,True)
    start, step = 76.45,2.13
    x0 = 70.5
    for j,(i,r) in enumerate(g.iterrows()):
        y = start-step*j
        if i in top.index or j%2==0:
            ax.axhspan(y-step/2,y+step/2,xmin=.035,xmax=.966,color="#e0f4ed" if i in top.index else "#f4f7fa",lw=0)
        date = pd.Timestamp(r.episode,unit="ms",tz="UTC")
        label(4,y,date.strftime("%Y-%m-%d  %H"),9.7,ink,i in top.index)
        label(23,y,str(int(r.n)),10,ink,False,"right")
        number(35,y,r.first_sum)
        if r.later_n:
            number(48,y,r.later_sum)
        else:
            label(48,y,"—",10,slate,False,"right")
        number(61,y,r.total,True)
        ax.barh(y,r.total*.015,left=x0,height=1.1,color=green if r.total>0 else rust)
    ax.vlines(x0,9.25,77.6,lw=.65,color="#9ab1bc")
    ax.hlines(8.5,4,96,color="#9ab1bc",lw=.85)
    label(4,6.4,"绿色底纹标出净收益最高的两段。横条以灰线为零点，向左为亏损，向右为盈利。",10,ink)
    label(4,4.3,"按相同名义金额累计，已扣除手续费、滑点并计入资金费。100 基点相当于单笔名义金额的 1%。",9.5,slate)
    label(4,2.3,"趋势段可能从零点开始。仅统计 UTC 08、16 时判断的交易。剔除最佳两段用于检验历史集中度。",9.5,slate)
    fig.savefig(out,dpi=155)
    plt.close(fig)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    cli.add_argument("output",type=Path)
    a = cli.parse_args()
    render(a.folder,a.output)
