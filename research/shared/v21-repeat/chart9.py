"""BTC repeat signals. Separate the matched comparison from the all-trades sample."""
from argparse import ArgumentParser
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
import numpy as np
import pandas as pd


def draw(folder,out):
    source = pd.read_csv(folder/"clock_effect.csv")
    rows = source[source.venue=="bn"].set_index("case")
    all_groups = pd.read_csv(folder/"groups.csv")
    chosen = all_groups.query("period=='main' and window=='open' and venue=='bn' and side==-1 and axis=='all'")
    stats = chosen.set_index(["shift","stage"])
    root = Path("/usr/share/fonts/opentype/noto")
    regular, bold = [FontProperties(fname=root/("NotoSansCJK-"+v+".ttc")) for v in ("Regular","Bold")]
    ink,gray,blue,orange,green,red = "#102c46","#536b7e","#1863b2","#b56211","#007360","#b64231"
    fig = plt.figure(figsize=(8.6,9.6),facecolor="white")
    ax = fig.add_axes([0,0,1,1])
    ax.set_xlim(0,100)
    ax.set_ylim(0,100)
    ax.set_axis_off()

    def label(x,y,s,size=10,c=ink,strong=False,align="left"):
        ax.text(x,y,s,ha=align,va="center",fontproperties=bold if strong else regular,
                fontsize=size,color=c)
    def val(x):
        return f"{x:+.2f}".replace("-","−")
    def money(x,y,z):
        label(x,y,val(z),11,green if z>0 else red,True,"right")

    label(5,96,"V21 第九轮    /    币安 BTCUSDT 空单    /    2022 年至 2026 年 12 月 15 日",10,gray)
    label(5,91,"入选空单仍有盈利，相对优势却反转了",19,ink,True)
    label(5,86.6,"每笔净基点，含手续费、滑点和资金费。100 基点相当于单笔初始名义金额的 1%。",10,gray)
    label(5,80.7,"01    先推迟执行，再重新选单",13,ink,True)
    ax.scatter([60,75],[80.7]*2,s=60,c=[blue,orange])
    label(62,80.7,"入选",10,blue,True)
    label(77,80.7,"匹配对照",10,orange,True)
    for x in [-75,-50,-25,0,25,50]:
        xx = 62+x*.385
        ax.vlines(xx,45,74,color="#b6c7d5" if x==0 else "#e3e9ef",lw=1.3 if x==0 else .8)
        label(xx,75.5,str(x).replace("-","−"),9,gray,False,"center")
    label(95,75.5,"差额",10,gray,True,"right")
    for i,(code,title) in enumerate(zip(["A","B","C"],["原名单、原时钟","原名单、晚四小时","新名单、晚四小时"])):
        y = 69-i*9.6
        r = rows.loc[code]
        label(5,y+1.35,title,11,ink,True)
        label(5,y-1.5,f"可配对 {int(r.n)} 笔",9.6,gray)
        x1,x2 = 62+np.array([r.target,r.control])*.385
        ax.plot([x1,x2],[y,y],color="#a6b9c9",lw=2,zorder=1)
        ax.scatter([x1,x2],[y,y],s=75,c=[blue,orange],zorder=2)
        label(x1,y+2.4,val(r.target),10,blue,True,"center")
        label(x2,y-2.4,val(r.control),10,orange,True,"center")
        money(95,y,r.gap)
    label(5,42.5,"原时钟在 UTC 08、16 时决策。晚四小时对应 UTC 12、20 时。两个时钟共享部分行情。",9.8,gray)
    ax.hlines(39.5,5,95,color="#b8c7d5",lw=.8)
    label(5,35.5,"02    只看每段第二笔，结果依赖少数行情",13,ink,True)
    label(5,31.9,"下表计入全部入选空单，包含未找到对照的交易。每行按该组的段内合计收益单独排名。",9.8,gray)
    label(5,27.4,"信号范围",10,gray)
    for x,s in [(54,"笔数"),(73,"原均值"),(95,"剔除最佳两段")]:
        label(x,27.4,s,10,gray,False,"right")
    for i,(k,stage) in enumerate([(0,"second"),(4,"second"),(0,"repeat"),(4,"repeat")]):
        y=23.2-i*4.25
        if i%2==0:
            ax.axhspan(y-2,y+2,xmin=.04,xmax=.96,color="#f1f5f9",lw=0)
        r = stats.loc[(k,stage)]
        label(5,y,("原时钟" if k==0 else "晚四小时")+"   ·   "+("仅第二笔" if stage=="second" else "第二笔及以后"),10.4)
        label(54,y,str(int(r.n)),10,ink,False,"right")
        money(73,y,r.net)
        money(95,y,r.ex_two)
    label(5,5.6,"三项主检验区间均包含零。这些数据只用于历史复核，剔除最佳两段用于检查收益集中度。",9.8,gray)
    fig.savefig(out,dpi=165)
    plt.close(fig)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    cli.add_argument("output",type=Path)
    a = cli.parse_args()
    draw(a.folder,a.output)
