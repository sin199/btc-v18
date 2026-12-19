"""Visual comparison with denominators and sensitivity shown separately."""
from argparse import ArgumentParser
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
import pandas as pd


def draw(folder,out):
    source = pd.read_csv(folder/"portfolios.csv")
    x = source.query("period=='main' and window=='open' and venue=='bn' and side==-1")
    portfolio = x.set_index(["state","clock"])
    risk = pd.read_csv(folder/"risk.csv").set_index("venue").loc["bn"]
    ci = pd.read_csv(folder/"ci.csv").set_index("metric")
    losses = pd.read_csv(folder/"losses.csv").query("venue=='bn'")
    fonts = [FontProperties(fname=f"/usr/share/fonts/opentype/noto/NotoSansCJK-{w}.ttc")
             for w in ["Regular","Bold"]]
    ink,gray,teal,blue,rust,line = "#132f48","#486279","#00766c","#2464a8","#b4412c","#dfe7ef"
    fig = plt.figure(figsize=(8.5,9.4),facecolor="white")
    ax = fig.add_axes([0,0,1,1],xlim=(0,100),ylim=(0,100))
    ax.set_axis_off()

    def text(x,y,label,size=11,color=ink,bold=False,align="left"):
        ax.text(x,y,label,ha=align,va="center",color=color,fontsize=size,
                fontproperties=fonts[int(bold)])

    text(6,95,"V21    /    第十轮                                  BTCUSDT 永续合约    ·    币安空单",10,blue,True)
    text(6,89.5,"等待四小时，胜率上升，净收益下降",21,ink,True)
    text(6,84,"2022-01-01 至 2026-12-15    ·    UTC 08、16 时    ·    手续费、滑点和资金费已计入",10,gray)
    ax.hlines(80.5,6,94,color=line,lw=1.5)
    text(6,76.8,"01    同一批排定时点，每次机会平均净赚多少？",14,ink,True)
    text(6,72.8,f"共 {int(risk.slots):,} 次机会，未开仓记零。条形为每次机会净基点。",10,gray)
    for a,t in zip([6,30,73,83,94],["执行方式","每次机会","笔数","胜率","每笔净基点"],strict=True):
        text(a,68,t,9,gray,align="left" if a<=30 else "right")
    for j,(label,s,k,c) in enumerate([("原时点入场","s000","early",teal),
                                      ("只推迟入场","s000","wait",blue),
                                      ("进出都推迟","s000","late",blue),
                                      ("进出推迟并重筛","s110","late",rust)]):
        row = portfolio.loc[(s,k)]
        y = 63.7-j*5.5
        text(6,y,label,10.7,ink,True)
        width = row.per_slot*42
        ax.barh(y,width,left=30,height=2.5,color=c)
        text(31.1+width,y,f"{row.per_slot:.3f}",10,c,True)
        text(73,y,f"{int(row.n)}",10.5,align="right")
        text(83,y,f"{row.win:.1%}",10.5,align="right")
        text(94,y,f"{row['mean']:+.2f}",10.5,c,True,"right")
    low,high = ci.loc["vs_early",["lo","hi"]]
    text(6,41.9,f"重筛相对原时点每次机会差 {risk.vs_early:+.3f} 基点，98.33% 区间为 {low:+.3f} 至 {high:+.3f}。",10,gray)
    ax.hlines(38.5,6,94,color=line,lw=1.5)
    text(6,34.6,"02    重筛后的收益集中在少数交易",14,ink,True)
    text(6,30.7,"以下按每笔成交计算净基点，两项剔除检验分别从完整样本开始。",10,gray)
    ax.vlines(57,14.8,28,color=gray,linewidth=.8)
    for j,(s,col) in enumerate([("重筛全部成交","mean110"),("去掉最佳三笔","ex3"),("去掉最佳两段","ex2")]):
        y = 26-j*4.8
        val = risk[col]
        c = teal if val>0 else rust
        text(6,y,s,10.7,ink,True)
        ax.barh(y,val*1.07,left=57,height=2.3,color=c)
        text(57+val*1.07+(1.2 if val>0 else -1.2),y,f"{val:+.2f}",11,c,True,
             "left" if val>0 else "right")
    ax.axhspan(4,12,xmin=.055,xmax=.946,color="#eff4f8",lw=0)
    text(8,9.6,f"原名单有 {losses.loss100.sum()} 笔到期净亏至少 1%，四小时趋势失效仅覆盖 {losses.caught.sum()} 笔。",11,ink,True)
    text(8,6.4,"两种入场均未证实稳定优势。100 基点等于名义金额的 1%。",9.5,gray)
    fig.savefig(out,dpi=165,metadata={"Software":"V21 offline research"})
    plt.close(fig)


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("out",type=Path)
    args = parser.parse_args()
    draw(args.folder,args.out)
