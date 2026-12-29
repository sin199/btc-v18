"""Five mobile-friendly figures generated directly from the verified tables."""
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Rectangle
from matplotlib.font_manager import FontProperties
import pandas as pd

from .base import check

FONT = Path("/usr/share/fonts/opentype/noto")
INK, SUB, LIGHT = "#112E3C","#455F70","#E1E9ED"
GREEN, RED, BLUE, WHITE = "#007565","#AA4430","#38569C","#FFFFFF"


def local_fonts(folder):
    '''Embed searchable Simplified Chinese in a TrueType PDF without shipping font files.'''
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont
    # Matplotlib's PDF Type 42 writer expects quadratic curves. The installed
    # Noto collection has cubic outlines. Convert only the glyphs in this report.
    needed = {ord(c) for c in Path(__file__).read_text() if c.isprintable()} | set(range(32,127))
    for weight in ("Regular","Bold"):
        with TTFont(FONT/("NotoSansCJK-"+weight+".ttc"),fontNumber=2) as source:
            check(source["name"].getDebugName(1)=="Noto Sans CJK SC","simplified Chinese face")
            mapping = {k:v for k,v in source.getBestCmap().items() if k in needed}
            names = [".notdef",*sorted(set(mapping.values()))]
            target = FontBuilder(source["head"].unitsPerEm,isTTF=True)
            target.setupGlyphOrder(names)
            target.setupCharacterMap(mapping)
            shapes = source.getGlyphSet()
            converted = {}
            for name in names:
                pen = TTGlyphPen(None)
                shapes[name].draw(Cu2QuPen(pen,1.0,reverse_direction=True))
                converted[name] = pen.glyph()
            target.setupGlyf(converted)
            target.setupHorizontalMetrics({n:source["hmtx"][n] for n in names})
            target.setupHorizontalHeader(ascent=source["hhea"].ascent,descent=source["hhea"].descent)
            target.setupOS2(usWeightClass=source["OS/2"].usWeightClass)
            title = "BTC Research SC"
            target.setupNameTable({0:source["name"].getDebugName(0),1:title,2:weight,
                                   3:title+" "+weight,4:title+" "+weight,6:"BTCResearchSC-"+weight,
                                   13:source["name"].getDebugName(13),14:source["name"].getDebugName(14)})
            target.setupPost()
            target.font["head"].created = target.font["head"].modified = source["head"].created
            target.font.recalcTimestamp = False
            target.save(folder/(weight+".ttf"))


def sheet(fonts,title,sub,period="2023.12 – 2026.05"):
    normal,bold = [FontProperties(fname=fonts/(s+".ttf")) for s in ("Regular","Bold")]
    fig = plt.figure(figsize=(7.2,10.6),dpi=160,facecolor=WHITE)
    base = fig.add_axes([0,0,1,1])
    base.set_axis_off()
    def rect(x,y,w,h,c):
        base.add_patch(Rectangle((x,y),w,h,color=c,ec="none",transform=base.transAxes))
    def text(x,y,msg,sz=11,col=INK,strong=False,ha="left"):
        fig.text(x,y,str(msg),fontsize=sz,color=col,ha=ha,va="center",fontproperties=bold if strong else normal)
    rect(0,.862,1,.138,INK)
    text(.055,.969,"BTCUSDT    /    RG22     ·     历史模拟",10,"#A1E2D1",True)
    text(.945,.969,period,10,"#C1D8E3",False,"right")
    text(.055,.925,title,20,WHITE,True)
    text(.055,.884,sub,10,"#DBEBEF")
    rect(.055,.052,.89,.0015,LIGHT)
    text(.055,.031,"币安 U 本位永续  ·  未接账户  ·  送达时间为模拟假设",9,SUB)
    return fig,rect,text


def emit(fig,path,pdf):
    check(not path.exists(),"new chart path")
    fig.savefig(path,metadata={"Software":"BTC Research"},facecolor=WHITE)
    if pdf is not None:
        pdf.savefig(fig)
    plt.close(fig)


def table(root,window="primary"):
    parts=[]
    for file,names in [("results",["X","B_on_X"]),("timing-results",["O","Z","F","U"])]:
        s=pd.read_csv(root/file/"summary.csv")
        parts.append(s[s.method.isin(names)&s.lag.isin([180,360])&(s.window==window)])
    return pd.concat(parts).set_index(["method","lag","group"])


def header(rect,text,y,number,title):
    text(.055,y,number,12,GREEN,True)
    text(.125,y,title,13,INK,True)


def progress(fig,text,index):
    text(.945,.031,f"{index}   /   5",9,SUB,True,"right")


def direction(root,path,fonts,pdf):
    s=table(root)
    fig,rect,text=sheet(fonts,"主窗月均超过 20 条，方向未达七成",
        "分开训练多空。固定模拟送达时间，比较收到后半小时的方向和第一段行情。")
    header(rect,text,.826,"01","收到后 30 分钟，方向判对多少？")
    for u,tag in ((.423,"每月"),(.565,"2 分钟"),(.73,"5 分钟"),(.889,"提醒数")):
        text(u,.782,tag,10,SUB,False,"center")
    for j,(name,label) in enumerate([("X","指数判向 X"),("B_on_X","同刻去掉指数"),("O","同刻旧方向 O"),
                                    ("Z","选时后旧方向 Z"),("F","一小时振幅 F")]):
        a,b=[s.loc[name,k,"all"] for k in (180,360)]
        y=.740-.046*j
        rect(.055,y-.019,.89,.038,"#E1F2EF" if name=="Z" else "#F0F4F7")
        text(.07,y,label,11,INK,True)
        for x,value in zip((.423,.565,.73,.889),(f"{a.n/30:.1f}",f"{a.right_rate:.2%}",f"{b.right_rate:.2%}",int(a.n)),strict=True):
            text(x,y,value,11,GREEN if name=="Z" else INK,True,"center")
    text(.055,.509,"2 和 5 分钟指判断完成到收到的等待时间。两档完全复用相同提醒。",10,SUB)
    rect(.055,.481,.89,.0015,LIGHT)
    header(rect,text,.449,"02","Z 收到后，先走出 0.20% 的是哪一边？")
    for x,c,tag in ((.055,GREEN,"先走对"),(.30,RED,"先走反"),(.555,LIGHT,"未触线或无法分辨")):
        rect(x,.397,.025,.014,c)
        text(x+.036,.404,tag,10,SUB)
    for y,k,tag in ((.353,180,"2 分钟"),(.29,360,"5 分钟")):
        r=s.loc["Z",k,"all"]
        text(.055,y,tag,11,INK,True)
        left=.21
        for count,c in ((r["first"],GREEN),(r.opposite,RED),(r.no_hit+r.tie,LIGHT)):
            w=.735*count/r.n
            rect(left,y-.022,w,.044,c)
            text(left+w/2,y,str(int(count)),11,WHITE if c!=LIGHT else INK,True,"center")
            left+=w
    a,b=[s.loc["Z",k,"all"] for k in (180,360)]
    text(.055,.232,f"按全部 {int(a.n)} 条计，首段判对率为 {a.first_rate:.2%} 和 {b.first_rate:.2%}。",11,INK,True)
    text(.055,.192,f"只看明确触线的提醒，两档各为 {a.conditional_first:.2%} 和 {b.conditional_first:.2%}。",10,SUB)
    rect(.055,.082,.89,.078,"#F9EEE9")
    text(.076,.132,f"每端扣 7 基点并计资金费，Z 每条均值为 {a.net:+.2f} 和 {b.net:+.2f} 基点。",10,RED,True)
    text(.076,.102,"用半小时衡量方向与成本。个人实际成交和离场结果未知。",9,INK)
    progress(fig,text,1)
    emit(fig,path,pdf)


def contrasts(root,path,fonts,pdf):
    s=table(root)
    z,o,f=[s.loc[n,180,"all"] for n in ("Z","O","F")]
    stats=pd.read_csv(root/"timing-results/paired.csv").query("primary==1").set_index(["reference","metric","lag"])
    switches=pd.read_csv(root/"timing-results/turnover.csv")
    common=int(switches.query("window=='primary' & lag==180 & group=='both' & reference=='F'").n.item())
    fig,rect,text=sheet(fonts,"更常等到波动，先动方向仍难判",
        "Z 保留旧方向，按多空模型分数之和选时。O 和 F 仅在挑选时点的办法上不同。")
    header(rect,text,.824,"03","等待 2 分钟时，明确触线的占比")
    for y,label,r,c in ((.761,"原选时 O",o,SUB),(.703,"模型选时 Z",z,GREEN),(.645,"振幅选时 F",f,BLUE)):
        rate=r.untied/r.n
        text(.055,y,label,10,INK,True)
        rect(.273,y-.014,.51,.028,LIGHT)
        rect(.273,y-.014,.51*rate,.028,c)
        text(.937,y,f"{rate:.2%}",11,c,True,"right")
    text(.055,.59,f"Z 的 {int(z.n)} 条提醒中，有 {common} 条也被只看一小时振幅的 F 选中。",10,SUB)
    rect(.055,.561,.89,.0015,LIGHT)
    header(rect,text,.526,"04","换成 Z 后，判对率相差几个百分点？")
    text(.055,.488,"横线为整月配对重抽的 99.375% 区间，跨过 0 表示未能确定优势。",9.5,SUB)
    def pos(x):
        return .37+(x+.06)*2.65
    for x in (-.05,0,.05,.10):
        text(pos(x),.441,("0" if x==0 else f"{100*x:+.0f}"),9,SUB,False,"center")
        rect(pos(x),.166,.0018,.254,SUB if x==0 else LIGHT)
    for i,(ref,metric,lag) in enumerate((r,k,l) for r in ("O","F") for k in ("right","first") for l in (180,360)):
        r=stats.loc[ref,metric,lag]
        y=.402-i*.031
        c=GREEN if r.low>0 else SUB
        desc="终点" if metric=="right" else "首段"
        text(.055,y,f"Z 对 {ref}   {desc}   {lag//60-1} 分",9.5,INK)
        rect(pos(r.low),y-.0012,pos(r.high)-pos(r.low),.0024,c)
        rect(pos(r.estimate)-.0065,y-.005,.013,.010,c)
        text(.939,y,f"{100*r.estimate:+.2f}",10,c,True,"right")
    text(.055,.119,"8 项比较中，只有相对 O 的两项首段增益下限为正。",11,INK,True)
    text(.055,.082,"相对简单振幅筛选，首段和终点均没有稳定增益。",10,SUB)
    progress(fig,text,2)
    emit(fig,path,pdf)


def budget(root,path,fonts,pdf):
    b=pd.read_csv(root/"distance/necessary.csv").query("from_gate=='Z' and goal=='joint'").set_index("window")
    d=pd.read_csv(root/"distance/distance.csv").query("from_gate=='Z'").set_index(["window","goal"])
    a,r=b.loc["primary"],b.loc["recent"]
    limits=d.loc["primary","joint"]
    recent=int(d.loc[("recent","joint"),"max_calls"])
    changes=int(d.loc[("primary","end"),"min_churn"])
    fig,rect,text=sheet(fonts,f"最近半年只改提醒时点，最多 {recent} 条",
        "固定这批候选的旧方向，假设事后知道所有答案。上限不能当作可兑现的准确率。",
        "2026.06 – 2026.11")
    header(rect,text,.825,"05","月均 20 条，首段至少要对几次？")
    text(.055,.776,f"6 个月需要 {int(r.needed)} 条提醒。若要达到 70%，两档各需至少 {int(r.need_each)} 次。",10,SUB)
    for y,name,n,c in ((.714,"目标",r.need_each,BLUE),(.65,"2 分钟",r.pool2,GREEN),(.586,"5 分钟",r.pool5,GREEN)):
        text(.055,y,name,11,INK,True)
        rect(.225,y-.018,.575,.036,LIGHT)
        rect(.225,y-.018,.575*n/r.need_each,.036,c)
        text(.935,y,f"{int(n)} 次",11,c,True,"right")
    text(.055,.52,f"全部 {int(r.pool)} 个候选里，快档总共只对了 {int(r.pool2)} 次。",11,INK,True)
    text(.055,.477,f"即使保留全部正确项，最多能选 {int(r.upper_one_lag)} 条。此限制含首段要求。",10,SUB)
    rect(.055,.437,.89,.0015,LIGHT)
    header(rect,text,.395,"06","主窗 30 个月，换时点代价多大？")
    text(.055,.35,f"原 Z 名单有 {int(a.current)} 条。要保留至少 {int(a.needed)} 条，首段各需 {int(a.need_each)} 次正确。",10,SUB)
    for x,count,desc in ((.055,limits.min_add,"至少换入"),(.36,limits.min_drop,"至少删除"),(.665,limits.min_churn,"最少决定变动")):
        rect(x,.218,.28,.101,"#E6F2F0")
        text(x+.14,.284,str(int(count)),17,GREEN,True,"center")
        text(x+.14,.244,desc,10,INK,True,"center")
    text(.055,.172,f"主窗最多能留下 {int(limits.max_calls)} 条。以上各下界分别求解，原名单保持不变。",9.5,SUB)
    text(.055,.127,f"即使只要求半小时多空各自达标，Z 也至少要改变 {changes} 个决定。",10,INK,True)
    text(.055,.081,"所有上限只适用于本次日历、方向与历史窗口。",9.5,SUB)
    progress(fig,text,3)
    emit(fig,path,pdf)


def movement(root,path,fonts,pdf):
    files=root/"seconds-results"
    grid=pd.read_csv(files/"grid.csv.gz").query("window=='primary' and group=='all' and method=='Z'").sort_values("wait")
    summary=pd.read_csv(files/"summary.csv").query("window=='primary' and group=='all' and method=='Z'").set_index("metric")
    a,b=summary.loc["right"],summary.loc["first"]
    check(len(grid)==181 and int(a.n)==695,"Z envelopes")
    fig,rect,text=sheet(fonts,"多等几秒，方向结论会变吗？",
        "Z 同一批提醒在判断结束后 120 至 300 秒逐秒回放。每个入口各自向后看半小时。")
    header(rect,text,.825,"07","提醒不变，只移动收到的时刻")
    for x,label,c in ((.056,"半小时方向",BLUE),(.43,"首段方向",GREEN)):
        rect(x,.774,.04,.005,c)
        text(x+.056,.777,label,10,INK)
    ax=fig.add_axes([.155,.503,.758,.235])
    ax.plot(grid.wait,grid.right/grid.n,color=BLUE,linewidth=1.8)
    ax.plot(grid.wait,grid["first"]/grid.n,color=GREEN,linewidth=1.8)
    ax.set_ylim(.20,.75)
    ax.set_xlim(120,300)
    ax.set_xticks([120,150,180,210,240,270,300])
    ax.set_yticks([.20,.30,.40,.50,.60,.70],["20%","30%","40%","50%","60%","70%"])
    ax.axhline(.70,lw=1.1,ls="--",color=RED)
    ax.grid(axis="y",color=LIGHT,linewidth=.65)
    ax.set_axisbelow(True)
    ax.spines[:].set_visible(False)
    ax.tick_params(color=LIGHT,labelcolor=SUB,labelsize=9)
    text(.53,.457,"收到时距判断结束的秒数",9,SUB,False,"center")
    header(rect,text,.407,"08","两端都判对，中间仍可能失效")
    for x,name in ((.36,"两端都对"),(.602,"中途失效"),(.832,"始终判对")):
        text(x,.353,name,10,SUB,False,"center")
    for y,r,name in ((.302,a,"半小时"),(.245,b,"首段")):
        rect(.055,y-.023,.89,.046,"#F0F4F7")
        text(.074,y,name,11,INK,True)
        for x,value,c in ((.36,r.both,INK),(.602,r.interior_error,RED),(.832,r.always,GREEN)):
            text(x,y,int(value),12,c,True,"center")
    text(.055,.18,f"在 {int(a.n)} 条提醒中，{int(a.mixed)} 条的半小时结论随送达时刻发生改变。",10.5,INK,True)
    text(.055,.137,f"逐秒等权时，半小时方向为 {a.uniform_rate:.2%}，首段为 {b.uniform_rate:.2%}。",10,SUB)
    text(.055,.094,"181 个时刻都是同一条提醒的假设情景。手机端实际延迟分布未知。",9.5,SUB)
    progress(fig,text,4)
    emit(fig,path,pdf)


def limit(root,path,fonts,pdf):
    scores=pd.read_csv(root/"millis-results/ceiling.csv").query("window=='primary' & method=='Z'").set_index("group")
    pair=pd.read_csv(root/"millis-results/sides.csv").query("window=='primary' & method=='Z'").iloc[0]
    a,u,d=(scores.loc[k] for k in ("all","long","short"))
    fig,rect,text=sheet(fonts,"如果收到的时间总能选对",
        "固定 Z 的时点和方向，只评收到后半小时。每条都允许事后挑选最有利的一毫秒。")
    header(rect,text,.825,"09","即使预知价格，方向能到七成吗？")
    rect(.055,.698,.89,.09,"#F9EEE9")
    text(.077,.754,f"{int(a.per_alert_ms)} / {int(a.n)}   ·   {a.max_rate:.2%}",17,RED,True)
    text(.077,.720,f"七成至少要判对 {int(a.need)} 条。{int(a.unreachable)} 条在整个等待区间里都没有一次判对。",10,INK)
    for x,msg in ((.392,"整秒最多"),(.602,"毫秒最多"),(.827,"理论上限")):
        text(x,.65,msg,10,SUB,False,"center")
    for r,y,label in ((u,.601,"多头"),(d,.545,"空头")):
        rect(.055,y-.023,.89,.046,"#F0F4F7")
        text(.073,y,f"{label}   {int(r.n)} 条",11,INK,True)
        for x,msg in ((.392,int(r.per_alert_sec)),(.602,int(r.per_alert_ms)),(.827,f"{r.max_rate:.2%}")):
            text(x,y,msg,11,RED if x>.8 and r.max_rate<.7 else INK,True,"center")
    text(.055,.489,"从 2 到 5 分钟，每条可选 180,001 个毫秒时刻。现实无法预知哪一刻最有利。",9.7,SUB)
    rect(.055,.454,.89,.0015,LIGHT)
    header(rect,text,.417,"10","如果所有提醒只用同一种延迟")
    required=(int(pair.quota)*7+9)//10
    for y,c,title,v in ((.354,BLUE,"所需正确数",required),(.293,GREEN,"最多可能对",int(a.common_bin_upper))):
        text(.055,y,title,10.5,INK,True)
        rect(.285,y-.017,.551,.034,LIGHT)
        rect(.285,y-.017,.551*v/required,.034,c)
        text(.935,y,str(v),12,c,True,"right")
    text(.055,.234,f"30 个月留 {int(pair.quota)} 条，要判对 {required} 条。任何统一延迟下都不超过 {int(a.common_bin_upper)} 条。",10.5,INK,True)
    text(.055,.184,f"即使看完答案再删，要求多空各达七成，最多也只能留 {int(pair.common_ms_upper)} 条。",10,SUB)
    text(.055,.133,"这是偏宽的排除上限。每秒内分别放宽两端价格范围，实际能达到的数量可能更少。",9.2,SUB)
    text(.055,.092,"只约束这份历史名单和等待区间，换时点或改方向后须另做检验。",9.2,SUB)
    progress(fig,text,5)
    emit(fig,path,pdf)


def run(root,folder):
    path=folder/"RG22.pdf"
    check(not path.exists(),"new document path")
    metadata={"Title":"RG22 BTCUSDT","Author":"BTC Research","Creator":"BTC Research",
              "CreationDate":datetime(2026,12,29,tzinfo=timezone.utc)}
    with TemporaryDirectory(prefix="rg22-") as work:
        fonts=Path(work)
        local_fonts(fonts)
        with matplotlib.rc_context({"pdf.fonttype":42}),PdfPages(path,metadata=metadata) as pdf:
            for render in (direction,contrasts,budget,movement,limit):
                render(root,folder/(render.__name__+".png"),fonts,pdf)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
