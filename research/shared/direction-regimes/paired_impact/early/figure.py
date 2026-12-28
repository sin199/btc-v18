"""Generate a phone-sized data figure from verified results. No network or live prices."""
import json
import sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.font_manager import FontProperties
import pandas as pd

from ..independent import demand,verify_files

BASE = Path(__file__).resolve().parent
INK,SOFT,GRID,LIGHT = "#132D43","#4D6575","#DCE6ED","#F0F5F8"
GREEN,RUST,TEAL,MINT = "#007768","#A74423","#6DE1C6","#E5F6F1"
WHITE = "#FFFFFF"


def draw(path):
    for stem in ["PERFORMANCE","BOUNDS","DELAYS"]:
        verify_files(BASE,stem)
    verify_files(BASE/"polling","RESULTS")
    demand(not path.exists(),"choose a new destination")
    f = Figure(figsize=(7.5,12.25),dpi=160,facecolor=WHITE)
    faces = [FontProperties(fname=Path("/usr/share/fonts/opentype/noto")/
            ("NotoSansCJK-"+weight+".ttc")) for weight in ("Regular","Bold")]
    def label(x,y,s,pt=12,fill=INK,strong=0,align="left"):
        f.text(x,y,str(s),fontsize=pt,ha=align,va="center",fontproperties=faces[strong],color=fill)
    def area(x,y,w,h,fill):
        f.add_artist(Rectangle((x,y),w,h,facecolor=fill,edgecolor="none",transform=f.transFigure,zorder=-1))
    def rule(x,y,x2,y2,c=GRID,w=.9):
        f.add_artist(Line2D([x,x2],[y,y2],color=c,lw=w,transform=f.transFigure,zorder=0))
    def read(key):
        return pd.read_csv(BASE/key)
    source = read("results/summary.csv")
    s = source[(source.method=="S")&(source["mode"]=="first")].set_index(["window","group","lag"])
    freq = read("results/frequency.csv").query("window=='primary'").set_index("method")
    a,b = [s.loc["primary","all",k] for k in (180,360)]
    lim = read("limits/frontier.csv").query("window=='primary' and method=='S' and target=='terminal'").iloc[0]
    strength = read("why/limits.csv").query("window=='primary' and group=='all'").set_index("method")
    q = read("polling/counts/summary.csv")
    q = q[(q.phase==0)&(q.method=="S")&(q.scenario=="ready")&(q.window=="primary")&
          (q.group=="all")].set_index("policy")
    demand(not json.loads((BASE/"results/decision.json").read_text())["passed"],"verdict")
    demand(a.n==b.n==q.loc["batch","sent"]==lim.n and lim.split<lim.floor and
           a.right<.7*a.n and b.right<.7*b.n,"headline")
    L,R=.055,.945
    area(0,.82,1,.18,INK)
    label(L,.968,"BTCUSDT   /   币安永续   ·   RG20D",11,TEAL,1)
    label(R,.968,"历史模拟    2023.12 – 2026.05",10,WHITE,0,"right")
    label(L,.915,"预警够多，半小时方向只对了约一半",21,WHITE,1)
    label(L,.862,f"主窗 {int(a.n)} 条    ·    月均 {freq.loc['S','per_month']:.1f} 条    ·    目标为多空各 70%",13,WHITE)
    label(L,.785,"收到预警后，哪一边先走出 0.20%？",16,INK,1)
    for j,(legend,colour) in enumerate([("先走对",GREEN),("先走反",RUST),("未触及",SOFT)]):
        x = [.055,.305,.555][j]
        area(x,.743,.016,.012,colour)
        label(x+.024,.749,legend,11,SOFT)
    for i,row in enumerate((a,b)):
        y = .704-i*.052
        label(L,y,["快档","慢档"][i],12,INK,1)
        x = .165
        values = [row.first_correct,row.first_opposite,row.no_touch]
        demand(sum(values)==row.n,"partition")
        for v,colour in zip(values,(GREEN,RUST,SOFT),strict=True):
            width = (R-.165)*v/row.n
            area(x,y-.018,width-.002,.036,colour)
            label(x+width/2,y,f"{int(v)}",13,WHITE,1,"center")
            x += width
    label(L,.609,"只看明确触线的情况，快档和慢档分别判对",11,SOFT)
    label(R,.609,f"{a.first_given_touch:.2%}  /  {b.first_given_touch:.2%}",12,GREEN,1,"right")
    rule(L,.582,R,.582)
    label(L,.548,"半小时后，方向判断对了多少？",16,INK,1)
    xs = [L,.412,.655,R]
    for i,k in enumerate(["样本","条数","快档正确率","慢档正确率"]):
        label(xs[i],.506,k,11,SOFT,0,"right" if i else "left")
    for i,(window,g,name) in enumerate([("primary","all","主窗全部"),("primary","long","主窗看多"),
           ("primary","short","主窗看空"),("recent","all","近期六个月")]):
        y = .47-.038*i
        if i==0:
            area(.04,y-.018,.92,.036,MINT)
        u,v = [s.loc[window,g,k] for k in (180,360)]
        label(xs[0],y,name,12,INK,1)
        for pos,k in zip(xs[1:],[int(u.n),f"{u.accuracy:.2%}",f"{v.accuracy:.2%}"],strict=True):
            label(pos,y,k,13,GREEN if not i else INK,1,"right")
        rule(L,y-.019,R,y-.019)
    label(L,.307,"两档都能提前至少五分钟判对首触的比例",14,INK,1)
    for i,(m,name) in enumerate([("S","新模型"),("O","旧模型"),("F","逆前 15 分钟走势")]):
        x = (L,.36,.665)[i]
        c = strength.loc[m]
        label(x,.271,name,11,SOFT)
        label(x,.236,f"{c.realized_rate:.2%}",17,GREEN if i==0 else INK,1)
        label(x+.155,.234,f"{int(c.both_lead)}/{int(c.n)}",10,SOFT)
    rule(L,.206,R,.206)
    label(L,.174,"只靠筛掉错误提醒，达不到月均 20 条",15,RUST,1)
    label(L,.137,f"即使预先知道结果，保留原方向并让两侧两档各达 70%，最多留下 {int(lim.split)} 条，",11,INK)
    label(L,.108,f"月均 {lim.split/lim.months:.2f} 条。原 {int(a.n)} 条中，每五分钟只读最新一分钟会漏 {int(q.loc['latest','suppressed'])} 条。",11,INK)
    area(0,0,1,.079,LIGHT)
    label(L,.054,"快慢档分别在信号算完后 2、5 分钟收到。近期为 2026 年 6 至 11 月，单独列示。",10,SOFT)
    label(L,.025,"轮询假设分钟边界可读，另留 30 秒送达。历史反复用于研究，没有实际收件或下单。",10,SOFT)
    f.savefig(path,format="png",metadata={"Software":"BTC Research"})


if __name__=="__main__":
    draw(Path(sys.argv[1]))
