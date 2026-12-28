"""Reproducible static research figure. Noto Sans CJK (regular, bold) and Matplotlib required."""
from pathlib import Path
import sys
import matplotlib
matplotlib.use("Agg")
from matplotlib import font_manager
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import pandas as pd


def render(source,dest):
    fonts = {}
    for bold in (0,1):
        name = "NotoSansCJK-"+("Bold" if bold else "Regular")+".ttc"
        path = Path("/usr/share/fonts/opentype/noto")/name
        if not path.is_file():
            raise ValueError("install Noto Sans CJK")
        fonts[bold] = font_manager.FontProperties(fname=path)
    navy,gray,pale,ink,blue,red = "#112A43","#536B7E","#DBE4E8","#112D3B","#00776C","#AE4524"
    fig = Figure(figsize=(8,10.6),dpi=160,facecolor="#FCFDFC")
    def label(x,y,text,size=12,c=ink,b=0,ha="left"):
        fig.text(x,y,text,va="center",ha=ha,fontsize=size,fontproperties=fonts[b],color=c)
    def line(x,y,u,v,color=pale,lw=1):
        fig.add_artist(Line2D([x,u],[y,v],lw=lw,color=color,transform=fig.transFigure))
    def rect(x,y,w,h,c):
        fig.add_artist(Rectangle((x,y),w,h,color=c,transform=fig.transFigure,zorder=-1))
    def csv(path):
        df = pd.read_csv(source/path)
        return df[df.window=="primary"]
    f = csv("results/summary.csv")
    f = f[(f["mode"]=="first")&(f.group=="all")&(f.used==1)].set_index(["method","lag"])
    freq = csv("results/frequency.csv").set_index("method").loc["K"]
    grid = csv("timing/grid.csv.gz")
    grid = grid[grid.group=="all"]
    cap = csv("limits/capacity.csv")
    cap = cap[(cap.method=="K")&(cap.case=="observed")].iloc[0]
    front = grid[grid.method=="K"]
    ideal = front[front.lag==60].iloc[0]
    k,b = f.loc["K",180],f.loc["K",360]
    if cap.all_min_rate_upper>=.7 or front.right.max()>=420:
        raise ValueError("revisit interpretation before exporting figure")
    x0,x1=.069,.932
    rect(0,.815,1,.185,navy)
    label(x0,.962,"BTCUSDT    /    币安永续    /    历史模拟",11,"#ACD7DA",1)
    label(x1,.962,"RG19",12,"#ACD7DA",1,"right")
    label(x0,.902,"笔数翻倍后，方向判断有多准？",24,"white",1)
    label(x0,.852,"主窗  2023.12 – 2026.05     ·     30 个自然月     ·     收到后观察 30 分钟",12,"#E2EFF8")
    for x,title,v,sub in [(x0,"月均提醒",f"{freq.per_month:.1f} 条",f"单月 {int(freq.min_month)} 至 {int(freq.max_month)} 条"),
                  (.38,"决策后等 2 分钟",f"{k.accuracy:.2%}",f"{int(k.right)} / {int(k.n)} 条判对"),
                  (.69,"决策后等 5 分钟",f"{b.accuracy:.2%}",f"{int(b.right)} / {int(b.n)} 条判对")]:
        label(x,.770,title,12,gray)
        label(x,.723,v,23,blue,1)
        label(x,.681,sub,11,gray)
    line(x0,.65,x1,.65)
    label(x0,.613,"更快看到提醒，有帮助吗？",17,navy,1)
    for x,c,text in [(.58,blue,"笔数法 697 条"),(.784,"#697992","旧方法 603 条")]:
        line(x,.610,x+.024,.610,c,2)
        label(x+.031,.610,text,9,c,1)
    ax = fig.add_axes([.128,.385,.783,.188],facecolor="#FCFDFC")
    for y in [.40,.50,.60]:
        ax.axhline(y,color=pale,zorder=0,lw=.9)
    ax.axhline(.70,color=red,ls=(0,(4,3)),lw=1.2)
    ax.text(328,.706,"目标 70%",color=red,fontsize=10,fontproperties=fonts[1],va="bottom",ha="right")
    for x in [120,300]:
        ax.axvline(x,color=pale,lw=1)
    for m,c in (("H","#697992"),("K",blue)):
        curve = grid[grid.method==m].sort_values("lag")
        ax.plot(curve.after_decision,curve.right/curve.n,color=c,lw=1.3)
        g = curve[curve.lag.isin([60,180,360])]
        ax.scatter(g.after_decision,g.right/g.n,s=28,edgecolor="white",linewidth=.6,color=c,zorder=4)
    ax.set(xlim=(-2,332),ylim=(.394,.75),xticks=[0,60,120,180,240,300,330],
           yticks=[.4,.5,.6,.7],yticklabels=["40%","50%","60%","70%"])
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0,colors=gray,pad=5,labelsize=10)
    label(.52,.338,"决策完成后的模拟等待时间（秒）",11,gray,0,"center")
    label(x0,.297,f"假设立刻收到，笔数法判对 {int(ideal.right)} 条（{ideal.right/ideal.n:.2%}）。331 种等待时间共用同一批提醒。",11,ink)
    rect(.054,.094,.892,.165,"#EDF5F2")
    label(.084,.226,"只删错判，仍无法兼顾月均 20 条和 70%",15,navy,1)
    label(.084,.186,f"30 个月至少留 600 条，两档各需判对 420 条。慢档合计只判对 {int(b.right)} 条。",11.5,ink)
    label(.084,.147,f"即使提前知道结果，保留至少 600 条时，两档中较低的正确率最多",11.5,ink)
    label(.906,.147,f"{cap.all_min_rate_upper:.2%}",14,red,1,"right")
    label(x0,.058,"方向按首笔价格的严格涨跌计算。平价、缺价不计对。费用与资金费另列于研究报告。",9.8,gray)
    label(x0,.029,"固定观察期只用于比较方向。价格来自币安公开历史成交，未观测真实收发或个人成交。",9.8,gray)
    if dest.exists():
        raise FileExistsError(dest)
    fig.savefig(dest,dpi=160,metadata={"Software":"RG19 / Matplotlib"})


if __name__=="__main__":
    render(*map(Path,sys.argv[1:]))
