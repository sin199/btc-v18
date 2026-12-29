"""One phone-size image of the four fixed contrasts and independently counted missed waves."""
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
from fontTools.ttLib import TTFont
import pandas as pd
from .figures import sheet,emit,header,FONT,INK,SUB,GREEN,RED,BLUE,LIGHT,WHITE
from .base import check


def run(root,dest):
    pairs=pd.read_csv(root/"rank-results/paired.csv")
    g=pairs[pairs.lo.notna()].sort_values(["side","lag"]).reset_index(drop=True)
    check(len(g)==4 and set(g.window)=={"primary"},"intervals")
    coverage=pd.read_csv(root/"attrition/signs.csv")
    down=coverage.query("window=='recent' and lag==180 and edge==0 and group=='down'").set_index("stage")
    missed=pd.read_csv(root/"attrition/reasons.csv")
    r=missed.query("window=='recent' and lag==180 and edge==0 and group=='down' and method=='Z'").iloc[0]
    with TemporaryDirectory() as tmp:
        folder=Path(tmp)
        for weight in ("Regular","Bold"):
            with TTFont(FONT/f"NotoSansCJK-{weight}.ttc",fontNumber=2) as face:
                check(face["name"].getDebugName(1)=="Noto Sans CJK SC","font")
                face.save(folder/(weight+".ttf"))
        fig,rect,text=sheet(folder,"排名筛选后，开仓方向更准吗？",
            "同方向、同训练期、同触发条件，配对比较收到后 30 分钟的方向。","主窗   2023.12 – 2026.05")
        header(rect,text,.828,"01","通过排名的时点与较早的未通过时点")
        for x,h in zip([.06,.27,.425,.56,.755],["方向 · 等候","配对数","通过组","对照组","相差百分点"],strict=True):
            text(x,.785,h,10,SUB,False,"left" if x<.1 else "right")
        for i,p in enumerate(g.itertuples(index=False)):
            y=.743-i*.042
            if i%2==0:
                rect(.055,y-.02,.89,.04,"#F0F5F6")
            label=("多" if p.side=="long" else "空")+"  ·  "+str((p.lag-60)//60)+" 分钟"
            text(.063,y,label,10.6,INK,True)
            for x,msg in [(.27,f"{p.n:,}"),(.425,f"{p.rate:.2%}"),(.56,f"{p.c_rate:.2%}")]:
                text(x,y,msg,11,INK,False,"right")
            text(.755,y,f"{100*p.delta:+.2f}",11,BLUE,True,"right")
            text(.931,y,f"{int(p.right)}/{int(p.n)}",9,SUB,False,"right")
        text(.931,.785,"通过答对",10,SUB,False,"right")
        n=int(g.lo.gt(0).sum())
        header(rect,text,.56,"02",f"四项比较中，{n} 项区间下限高于零")
        text(.055,.523,"每次整月重抽，重复 20,000 次。点为正确率差，线为 98.75% 区间。",9.8,SUB)
        bound=math.ceil(100*max(abs(g.lo).max(),abs(g.hi).max())/2)*2
        def pos(value):
            return .405+.209*value*100/bound
        for y in (.467,.424,.381,.338):
            rect(.196,y-.00075,.418,.0015,LIGHT)
        rect(.404,.317,.002,.17,"#8095A4")
        for a,msg in [(.196,f"−{bound}"),(.405,"0"),(.614,f"+{bound}")]:
            text(a,.496,msg,8.7,SUB,False,"center")
        for i,p in enumerate(g.itertuples(index=False)):
            y=.467-i*.043
            label=("多" if p.side=="long" else "空")+"  ·  "+str((p.lag-60)//60)+" 分钟"
            text(.055,y,label,10,INK)
            color=GREEN if p.lo>0 else RED if p.hi<0 else BLUE
            rect(pos(p.lo),y-.0017,pos(p.hi)-pos(p.lo),.0034,color)
            rect(pos(p.delta)-.007,y-.0048,.014,.0096,color)
            text(.94,y,f"[ {100*p.lo:+.2f},  {100*p.hi:+.2f} ] 个百分点",9.5,INK,False,"right")
        rect(.055,.298,.89,.0015,LIGHT)
        header(rect,text,.267,"03","近期下行波段的漏报集中在哪一步")
        text(.055,.231,"2026 年 6 至 11 月，等候 2 分钟，按触线分钟起点回查前 5 至 30 分钟。",9.7,SUB)
        vals=[int(r.total),int(r.total-down.loc["candidate","empty"]),int(r.total-down.loc["ranked","empty"]),
              int(r.total-down.loc["merged","empty"]),int(r.aligned)]
        labels=["下行波段","有原始候选","过排名","过冷却","Z 提前报空"]
        for i,(num,name) in enumerate(zip(vals,labels,strict=True)):
            x=.126+.184*i
            text(x,.181,f"{num:,}",17,INK if i!=4 else RED,True,"center")
            text(x,.145,name,9.8,SUB,False,"center")
            if i<4:
                text(x+.092,.181,"›",18,"#859AA3",False,"center")
        text(.055,.101,f"合并冷却后，Z 报对 {r.aligned} 段、报反 {r.opposite} 段、沉默 {r.silent} 段。",10.5,INK,True)
        text(.055,.073,"上面按配对时点计算准确率，这里按独立波段计算覆盖。两者分母不同。",9.7,SUB)
        emit(fig,dest,None)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
