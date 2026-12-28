"""Phone-sized Chinese summary generated only from the audited data tables."""
from pathlib import Path
import sys
import matplotlib
matplotlib.use("Agg")
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.font_manager import FontProperties
from .tables import Review,NAMES
from .base import check

NAVY = "#112D43"
TEAL = "#006F68"
BLUE = "#3D6793"
ORANGE = "#AC4829"
SOFT = "#5A707D"
GRID = "#DAE4E7"
MINT = "#E7F4F1"
WHITE = "#FFFFFF"


def render(target):
    check(not target.exists(),"use new destination")
    review = Review()
    families = []
    for kind in ("Regular","Bold"):
        p = Path("/usr/share/fonts/opentype/noto")/("NotoSansCJK-"+kind+".ttc")
        check(p.is_file(),"Noto Sans CJK required")
        families.append(FontProperties(fname=p))
    fig = Figure(figsize=(8.5,12),dpi=160,facecolor=WHITE)
    def label(x,y,words,size=12,color=NAVY,bold=0,align="left"):
        fig.text(x,y,str(words),fontproperties=families[bold],fontsize=size,color=color,
                 ha=align,va="center")
    def line(x0,y0,x1,y1,color=GRID,size=.8,style="-"):
        fig.add_artist(Line2D([x0,x1],[y0,y1],transform=fig.transFigure,lw=size,color=color,
                              solid_capstyle="butt",linestyle=style))
    def rect(x,y,w,h,color):
        fig.add_artist(Rectangle((x,y),w,h,facecolor=color,edgecolor="none",
                                 transform=fig.transFigure,zorder=-2))
    def head(y,labels,columns):
        for x,title in zip(columns,labels,strict=True):
            label(x,y,title,10,SOFT,1,"left" if x==columns[0] else "right")
    def value(x,y,n,accent=NAVY):
        label(x,y,n,13,accent,1,"right")
    def pct(z):
        return f"{z*100:.2f}%"
    L,R=.055,.945
    rect(0,.844,1,.156,NAVY)
    label(L,.971,"BTCUSDT   /   币安 U 本位永续合约     ·     RG20 及 RG20B",11,"#8EE2CC",1)
    label(R,.971,"历史模拟",11,WHITE,1,"right")
    label(L,.925,"收到预警后，方向还准吗？",26,WHITE,1)
    label(L,.879,"主窗月均都超过 20 条，两个送达档均未达到 70% 正确率。",13,WHITE)
    label(L,.811,"01    收到后 30 分钟的涨跌方向",16,NAVY,1)
    label(R,.811,"2024.12 至 2026.05",11,SOFT,0,"right")
    cols = [L,.391,.536,.670,.806,R]
    head(.773,["方案","总数","月均","3 分钟","6 分钟","删减上限"],cols)
    line(L,.758,R,.758)
    names = {"K":"K   同分钟触发","X":"X   原时点改向","L":"L   先盘整再翻倍","R":"R   先翻倍再盘整"}
    for n,c in enumerate(NAMES):
        y = .735-.040*n
        if c in ("L","R"):
            rect(.041,y-.019,.918,.038,MINT)
        a,b = [review.point("primary",c,delay) for delay in (180,360)]
        label(L,y,names[c],12,NAVY,1)
        for x,text in zip(cols[1:],[int(a.n),f"{a.n/18:.1f}",pct(a.accuracy),pct(b.accuracy),
                                    pct(review.limit.loc["primary",c].upper_any)],strict=True):
            value(x,y,text,TEAL if c in ("L","R") and x in cols[3:5] else NAVY)
        line(L,y-.020,R,y-.020)
    label(L,.566,"删减上限是假定事后知道对错、只删不改并保留 360 条以上时，两档较低正确率的最大值。",9.9,SOFT)
    label(L,.521,"02    先走对 0.2% 的提醒有多少",16,NAVY,1)
    label(R,.521,"主窗  ·  3 分钟档",11,SOFT,0,"right")
    colors = [TEAL,ORANGE,"#DCE6EA"]
    for j,(caption,place) in enumerate(zip(["先对","先反","未触及或无法判先后"],[L,.25,.447],strict=True)):
        rect(place,.486,.016,.011,colors[j])
        label(place+.026,.492,caption,10,SOFT)
    label(R,.492,"单位为条",10,SOFT,0,"right")
    for i,c in enumerate(["K","L","R"]):
        v = review.path("primary",c,180)
        y=.457-i*.039
        label(L,y,c,13,NAVY,1)
        xx=.106
        for j,num in enumerate([int(v["first"]),int(v.first_wrong),int(v.n-v["first"]-v.first_wrong)]):
            width=num*.83/v.n
            if width>0:
                rect(xx,y-.013,width-.002,.026,colors[j])
                label(xx+width/2,y,num,11,WHITE if j!=2 else NAVY,1,"center")
            xx+=width
    label(L,.343,"按收取首价起算，30 分钟内哪一侧先触线就记哪一侧。未触及和同秒双触都不计先对。",10,SOFT)
    label(L,.302,"03    随后六个月的表现",16,NAVY,1)
    label(R,.302,"2026.06 至 2026.11",11,SOFT,0,"right")
    cols=[L,.412,.585,.758,R]
    head(.269,["方案","总数","3 分钟","6 分钟","6 分钟净基点"],cols)
    line(L,.254,R,.254)
    for j,c in enumerate(NAMES):
        a,b = [review.point("recent",c,d) for d in (180,360)]
        y=.234-.034*j
        label(L,y,names[c],12,NAVY,1)
        for x,txt in zip(cols[1:],[int(a.n),pct(a.accuracy),pct(b.accuracy),f"{b.net_bp:+.2f}"],strict=True):
            value(x,y,txt,ORANGE if x==R and b.net_bp<0 else NAVY)
        line(L,y-.017,R,y-.017)
    rect(0,0,1,.097,"#F1F5F7")
    label(L,.075,"时间从触发分钟起点算起，按目标时刻后十秒内的首笔成交取价。X 和 K 使用同一批时点。",10,SOFT)
    label(L,.050,"翻倍指成交笔数首次达到前 30 分钟均值两倍。L 为预设检验，R 为对照，不能事后替换。",10,SOFT)
    label(L,.025,"净基点为每端计 7 基点及资金费后的平均变动。未模拟个人成交，历史重复使用，无线上变动。",10,SOFT)
    fig.savefig(target,format="png",metadata={"Software":"BTC Research"})


if __name__=="__main__":
    render(Path(sys.argv[1]))
