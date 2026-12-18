"""Plot historical outcomes and annual big-loss frequencies from the paired comparison."""
from argparse import ArgumentParser
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd


def plot(source,intervals,out):
    data = pd.read_csv(source).query("venue=='bn'")
    ink,grey,blue,orange = "#162D43","#465F75","#2563A8","#AE5913"
    plt.rcParams.update({"font.family":"Noto Sans CJK JP","axes.unicode_minus":False,
                          "axes.spines.top":False,"axes.spines.right":False,
                          "axes.spines.left":False,"axes.spines.bottom":False})
    fig = plt.figure(figsize=(9,8),facecolor="white")
    fig.text(.055,.94,"双所同向时，大额亏损较少，小额亏损更多",fontsize=19,color=ink,weight="bold")
    fig.text(.055,.896,"币安 BTCUSDT 永续    /    2022-01-01 至 2026-12-15    /    UTC 08、16 时决策",
             fontsize=11,color=grey)
    top = fig.add_axes([.205,.635,.74,.165])
    top.axis("off")
    low = fig.add_axes([.112,.164,.83,.285])
    for i,(key,label,color) in enumerate([("agree","双所同向",blue),("split","资金费分歧",orange)]):
        group = data[data.group==key]
        main = group[group.year=="all"].iloc[0]
        top.text(-.02,1-i,label+"\n"+str(main.n)+" 笔",ha="right",va="center",
                 fontsize=11.5,color=ink)
        left = 0.
        for field,tint,fg in [("large","#AC413A","white"),("small","#F6CDB9",ink),
                              ("win","#18765F","white")]:
            value = main[field+"_rate"]
            top.barh(1-i,value,left=left,color=tint,height=.68)
            top.text(left+value/2,1-i,f"{value:.1%}",ha="center",va="center",color=fg,
                     fontsize=12,weight="bold")
            left += value
        assert abs(left-1)<1e-10
        years = group[group.year!="all"].sort_values("year")
        at = np.arange(len(years))+(i-.5)*.37
        low.bar(at,years.large_rate,width=.33,color=color,label=label)
        for x,y in zip(at,years.large_rate):
            low.text(x,y+.007,f"{y:.1%}",ha="center",fontsize=10,color=color)
    top.set_xlim(0,1)
    for x,title,c in [(.205,"净亏至少 1%","#AC413A"),(.46,"净亏小于 1%","#F6CDB9"),(.71,"净盈利","#18765F")]:
        fig.text(x,.83,"■",color=c,fontsize=14)
        fig.text(x+.03,.831,title,color=ink,fontsize=11)
    fig.text(.055,.54,"分年看净亏至少 1% 的比例",color=ink,fontsize=15,weight="bold")
    low.set_xticks(range(len(years)),years.year)
    low.set_axisbelow(True)
    low.yaxis.set_major_formatter(PercentFormatter(1,decimals=0))
    low.set_yticks([0,.1,.2,.3])
    low.grid(axis="y",lw=.7,color="#DBE3EA")
    low.tick_params(labelsize=11,length=0,pad=8,colors=grey)
    low.legend(loc="lower right",bbox_to_anchor=(1.03,1.19),frameon=False,ncol=2,
               labelcolor=ink,fontsize=11)
    fig.text(.055,.071,"每笔从信号后 5 分钟开盘持有至下一个 8 小时结算点，含费滑和资金费。",color=grey,fontsize=10.5)
    loss = pd.read_csv(intervals).set_index("metric").loc["loss_gap"]
    note = (f"分歧组与同向组的大额亏损率差为 {100*loss.estimate:.2f} 个百分点，"
            f"98.33% 区间为 {100*loss.lo:+.2f} 至 {100*loss.hi:+.2f} 个百分点。")
    fig.text(.055,.032,note.replace("-","−"),color=grey,fontsize=10.5)
    fig.savefig(out,dpi=150)
    plt.close(fig)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--source",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    cli.add_argument("--intervals",type=Path,default=Path("results/intervals.csv"))
    args = cli.parse_args()
    plot(args.source,args.intervals,args.output)
