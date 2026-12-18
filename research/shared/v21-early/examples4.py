"""Render two chronological trade examples from the primary period (optional)."""
from argparse import ArgumentParser
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd

from replay4 import dataset, read


def draw(folder,out):
    plt.rcParams.update({"font.family":"Noto Sans CJK JP","axes.unicode_minus":False,
                         "axes.spines.top":False,"axes.spines.right":False,
                         "axes.spines.left":False,"axes.spines.bottom":False})
    bars,_ = dataset("fresh")
    trades = read(folder/"trades.csv.gz").query("period=='fresh' and status=='fill'")
    legs = read(folder/"legs.csv.gz").query("period=='fresh'")
    changes = read(folder/"moves.csv.gz").query("period=='fresh' and model=='Early'")
    full = trades[trades.model=="Early"].set_index("t").sort_index()
    half = trades[trades.model=="Half"].set_index("t").loc[full.index]
    # First observation of each predetermined explanation, no ranking by P&L.
    examples = [(full[half.half.eq(1)&full.reason.eq("initial")].index[0],"触及 1R 后回撤至初始止损"),
                (full[full.moves.gt(0)].index[0],"达到 2R 后启动跟踪")]
    ink,slate,red,green,blue,gold = "#16293E","#475D74","#C34239","#08785F","#1F5FBB","#AC5F06"
    fig = plt.figure(figsize=(9,9.3),facecolor="white")
    fig.text(.055,.952,"同样的空单，两种退出路径",color=ink,fontsize=21,weight="bold")
    fig.text(.055,.914,"币安 BTCUSDT 永续   /   五分钟线   /   UTC   /   价格单位 USDT",color=slate,fontsize=11)
    legend = [Line2D([],[],color=clr,ls=style,lw=2,marker=mark,label=label) for clr,style,mark,label in [
        (ink,":",None,"入场价"),(gold,"--",None,"2R 收盘门槛"),(red,"-","X","全仓止损线与退出"),
        (blue,"None","D","1R 平半与余仓退出")]]
    fig.legend(handles=legend,loc="lower left",bbox_to_anchor=(.043,.845),frameon=False,ncol=4,
               fontsize=10.5,labelcolor=ink,columnspacing=1.4)
    for n,(t,title) in enumerate(examples):
        r,h = full.loc[t],half.loc[t]
        assert r.side==h.side==-1
        path = legs[legs.t==t]
        part = path[path.model=="Half"]
        close = path[path.model=="Early"].iloc[0]
        first,last = int(r.start),int(close.j)
        assert first<=part.j.min() and part.j.max()<=last
        seq = bars.loc[first:last]
        time = pd.to_datetime(seq.t,unit="ms",utc=True)
        y = .805-n*.395
        fig.text(.055,y,title,color=ink,weight="bold",fontsize=15)
        fig.text(.945,y,time.iloc[0].strftime("%Y-%m-%d"),ha="right",fontsize=12,color=slate)
        pnl = f"入场 {r.entry:.2f}     初始止损 {r.initial:.2f}     移损 {int(r.moves)} 次"
        fig.text(.055,y-.033,pnl,color=slate,fontsize=10.4)
        fig.text(.945,y-.033,f"净基点    平半 {h.funded:+.2f}    全仓 {r.funded:+.2f}",
                 ha="right",color=ink,fontsize=10.4)
        ax = fig.add_axes([.118,y-.318,.828,.26])
        ax.set_axisbelow(True)
        ax.grid(axis="y",lw=.7,color="#DCE5EC")
        ax.tick_params(length=0,pad=7,colors=slate,labelsize=10)
        ax.axhline(r.entry,ls=":",color=ink,lw=1.4)
        ax.axhline(r.target,ls="--",color=gold,lw=1.4)
        for a in seq.itertuples():
            clr = green if a.c>=a.o else "#A45853"
            ax.vlines(a.Index,a.l,a.h,lw=1.15,color=clr)
            ax.add_patch(Rectangle((a.Index-.27,min(a.o,a.c)),.54,max(abs(a.c-a.o),.12),color=clr))
        stop = pd.Series(r.initial,index=seq.index)
        for change in changes[changes.t==t].itertuples():
            stop.loc[change.j:] = change.stop
        ax.stairs(stop,np.arange(first,last+2)-.5,baseline=None,color=red,lw=2.1)
        ax.scatter(part.j,part.price,s=72,marker="D",color=blue,edgecolor="white",zorder=5)
        ax.scatter(last,close.price,s=115,marker="X",color=red,edgecolor="white",zorder=6)
        ax.set_xlim(first-.8,last+.8)
        ax.set_xticks(seq.index[::4],time.dt.strftime("%H:%M").iloc[::4])
        ax.margins(y=.08)
    fig.text(.055,.022,"两类路径各取新增段首例。横轴为每根线的开盘时间，盘中成交只定位到五分钟区间。",color=slate,fontsize=10)
    fig.savefig(out,dpi=165)
    plt.close(fig)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    draw(args.results,args.output)
