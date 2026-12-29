"""Four mobile-friendly figures generated directly from the verified tables."""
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

from .design import check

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
    text(.055,.969,"BTCUSDT    /    RG21     ·     历史模拟",10,"#A1E2D1",True)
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


def direction(root,dest,fonts,pdf=None):
    frame = pd.read_csv(root/"results/summary.csv")
    selected = frame[(frame.clock=="15:50")&(frame.method=="W")&(frame.window=="primary")]
    table = selected.set_index(["lag","group"])
    a,b = table.loc[180,"all"],table.loc[360,"all"]
    msg = "方向未达 70%" if min(a.accuracy,b.accuracy)<.7 else "另看多空与首段"
    fig,rect,label = sheet(fonts,f"月均 {a.sent/30:.1f} 条，{msg}",
        f"每周一至周五纽约 15:50 判断，共 {int(a.sent)} 次。两种延迟使用同一份方向。")
    label(.055,.828,"01    收到后，先走出 0.20% 的是哪一边？",13,INK,True)
    for x,color,name in [(.06,GREEN,"先走对"),(.31,RED,"先走反"),(.57,LIGHT,"未触线或无法分辨")]:
        rect(x,.784,.024,.014,color)
        label(x+.036,.791,name,10,SUB)
    for y,z,name in [(.733,a,"2 分钟"),(.636,b,"5 分钟")]:
        label(.055,y,name,11,INK,True)
        x = .216
        for n,c in [(z.first_correct,GREEN),(z.first_opposite,RED),
                    (z.sent-z.first_correct-z.first_opposite,LIGHT)]:
            w = .728*n/z.sent
            rect(x,y-.022,w,.044,c)
            if w>.048:
                label(x+w/2,y,str(int(n)),11,INK if c==LIGHT else WHITE,True,"center")
            x += w
        label(.216,y-.046,f"占全部提醒 {z.touch_per_signal:.2%}    /    仅计明确触线 {z.conditional:.2%}",10,SUB)
    rect(.055,.56,.89,.0016,LIGHT)
    label(.055,.527,"02    再看半小时方向，多空分开",13,INK,True)
    label(.055,.493,"延迟",10,SUB)
    for x,txt in [(.33,"看多"),(.59,"看空"),(.86,"全部")]:
        label(x,.493,txt,10,SUB,False,"center")
    for y,k in [(.448,180),(.367,360)]:
        rect(.055,y-.04,.89,.074,"#F1F6F8")
        label(.069,y-.002,f"{(k-60)//60} 分钟",11,INK,True)
        for x,group in zip([.33,.59,.86],["long","short","all"],strict=True):
            z = table.loc[k,group]
            label(x,y+.012,f"{z.accuracy:.2%}",13,BLUE if group=="all" else INK,True,"center")
            label(x,y-.019,f"{int(z.right)} / {int(z.sent)}",9,SUB,False,"center")
    label(.055,.3,"平价或缺价不计对。半小时用于统一比较，未指定个人平仓方式。",9,SUB)
    rect(.055,.274,.89,.0016,LIGHT)
    label(.055,.242,"03    加入主动买卖和涨跌幅差，改对了几次？",13,INK,True)
    changes = pd.read_csv(root/"results/substitutions.csv")
    g = changes[(changes.clock=="15:50")&(changes.window=="primary")&
                (changes.reference=="P")&(changes.metric=="right")].set_index("lag")
    for y,k,z in [(.197,180,a),(.158,360,b)]:
        r = g.loc[k]
        label(.055,y,f"{(k-60)//60} 分钟",11,INK,True)
        label(.211,y,f"改对 {int(r.gain)}    改错 {int(r.loss)}",10,INK)
        label(.55,y,f"净增 {int(r.net):+d}",10,INK,True)
        label(.945,y,f"费后 {z.net_bp:+.2f} bp",10,RED if z.net_bp<0 else GREEN,True,"right")
    label(.055,.111,f"参照为同一时点的纯价格模型。两者有 {int(g.loc[180].different)} 次判断不同。",9,SUB)
    label(.055,.081,"费后为主模型每次平均变化，含历史资金费和进出各 7 基点的成本。",9,SUB)
    emit(fig,dest,pdf)


def clock(root,dest,fonts,pdf=None):
    frame = pd.read_csv(root/"mechanism/profile.csv")
    m = pd.read_csv(root/"mechanism/effects.csv")
    check(len(frame)==120 and len(m)==70,"expected data points")
    fig,rect,label = sheet(fonts,"纽约下午 4 点前后，波动怎么变？",
                           "同日比较下午 4 点与 3 点。横轴 0 为各自整点，负值在整点之前。")
    font = FontProperties(fname=fonts/"Regular.ttf",size=9)
    for x,col,tag in [(.15,GREEN,"16:00 主时段"),(.57,BLUE,"15:00 同日对照")]:
        rect(x,.816,.05,.005,col)
        label(x+.064,.819,tag,11,col,True)
    for y,metric,name in [(.59,"avg_trades","每分钟原始成交笔数"),(.337,"avg_range_bp","每分钟高低差均值（基点）")]:
        label(.055,y+.177,name,12,INK,True)
        ax = fig.add_axes([.124,y,.81,.153])
        ax.axvline(0,color="#7F929E",ls="--",lw=1)
        for key,color in [("14:50",BLUE),("15:50",GREEN)]:
            z = frame[(frame.window=="primary")&(frame.clock==key)]
            ax.plot(z.minute,z[metric],color=color,lw=2.2,marker="o",markersize=2.8)
        ax.set_xlim(-10,19)
        ax.set_ylim(bottom=0)
        ax.grid(axis="y",color=LIGHT,zorder=-5)
        for s in ax.spines.values():
            s.set_visible(False)
        ax.set_xticks([-10,-5,0,5,10,15,19])
        ax.tick_params(axis="both",length=0,pad=5,labelsize=9,labelcolor=SUB)
        ax.set_xlabel("相对整点的分钟数",fontproperties=font,color=SUB)
    rect(.055,.261,.89,.0016,LIGHT)
    label(.055,.23,"前后各五分钟，变化相差多少？",13,INK,True)
    delta = m[(m.window=="primary")&(m.comparison=="difference")].set_index("metric")
    for k,y,title in [("abs_bp",.18,"变动绝对值"),("signed_bp",.137,"按已发方向")]:
        r=delta.loc[k]
        label(.055,y,title,11,INK,True)
        label(.33,y,f"{r.estimate:+.2f} bp",11,BLUE,True)
        label(.945,y,f"95% 区间   [{r.low:+.2f}, {r.high:+.2f}] bp",10,SUB,False,"right")
    label(.055,.095,"分别计算整点后减整点前，再用 16 点变化减 15 点变化。",9,SUB)
    label(.055,.07,"主窗同日配对，按月重抽。波动增大本身不能证明方向更准。",9,SUB)
    emit(fig,dest,pdf)


def capacity(root,dest,fonts,pdf=None):
    q = pd.read_csv(root/"limits.csv")
    bounds = q[(q.clock=="15:50")&(q.window=="primary")&(q.target=="advance")].iloc[0]
    joint = pd.read_csv(root/"joint.csv")
    j = joint[(joint.clock=="15:50")&(joint.window=="primary")].set_index("goal")
    fig,box,note = sheet(fonts,"少发一些能达到目标吗？",
        "每月平均 20 条，30 个月至少 600 条。两种延迟都要有 70% 判断正确。")
    note(.055,.818,"01    提前判断的机会有多少？",13,INK,True)
    note(.055,.775,"每档至少需要 420 次机会，两档中至少 240 次必须能选同一方向。",10,SUB)
    nums = (bounds.same+bounds.opposed+bounds.fast_only,
            bounds.same+bounds.opposed+bounds.slow_only,bounds.same)
    for y,name,n,need in zip((.697,.608,.519),("2 分钟","5 分钟","两档同向"),nums,(420,420,240),strict=True):
        n = int(n)
        note(.055,y,name,10,INK,True)
        box(.235,y-.011,.408,.022,LIGHT)
        box(.235,y-.011,.408*n/420,.022,BLUE)
        box(.235+.408*need/420-.002,y-.018,.004,.036,INK)
        note(.685,y,f"{n} / {need}",10,INK,True)
        note(.945,y,f"缺 {need-n}",10,RED,True,"right")
    note(.055,.461,"蓝色为逐笔确认的机会数。黑线为达到目标的必要数量。",9,SUB)
    note(.055,.43,"收到前尚未触线，收到至少 5 分钟后才首次走出 0.20%，方向可辨。",9,SUB)
    box(.055,.397,.89,.0015,LIGHT)
    note(.055,.358,"02    如果事先知道结果，最多能留下多少？",13,INK,True)
    for y,title,n in ((.303,"保留原方向，只要求多空各自半小时判断达标",j.loc["end","fixed_max"]),
                      (.252,"保留原方向，同时要求全部提醒的首段达标",j.loc["joint","fixed_max"]),
                      (.201,"允许任意改向，单独要求严格提前达标",bounds.upper)):
        note(.055,y,title,10,INK)
        note(.945,y,f"{int(n)} 条",11,RED,True,"right")
    box(.055,.081,.89,.083,"#EEF5F6")
    note(.075,.138,"仅靠删选，达不到 600 条。即使允许改向且已知答案，",10,INK,True)
    note(.075,.107,f"严格提前达标的上限也只有月均 {bounds.upper/30:.2f} 条。",10,INK,True)
    emit(fig,dest,pdf)


def benchmark(root,dest,fonts,pdf=None):
    old = pd.read_csv(root/"history/results/summary.csv")
    new = pd.read_csv(root/"results/summary.csv")
    def summarize(df,period,key,method):
        frame = df[(df[key]==period)&(df.method==method)&(df.clock=="15:50")&(df.group=="all")]
        cols = ["sent","right","first_correct","net_bp"] if key=="window" else [
                "sent","end_ok","first_ok","net_bp"]
        r = frame.set_index("lag").loc[[180,360],cols].to_numpy()
        check(r.shape==(2,4) and r[0,0]==r[1,0]>0,"common dates")
        return int(r[0,0]),r[:,1]/r[:,0],r[:,2]/r[:,0],r[:,3]
    a = summarize(old,"all","period","fade50")
    b,c,d,e = [summarize(new,w,"window",key) for w in ("primary","recent") for key in ("fade50","W")]
    fig,box,note = sheet(fonts,"简单规则换个时期还有效吗？",
        "过去 50 分钟上涨就判空，下跌就判多。各段独立统计，均为纽约 15:50。",
        "分期复核    /    不合并样本")
    note(.055,.814,"01    半小时方向正确率",13,INK,True)
    for x,txt in ((.055,"范围与方法"),(.50,"次数"),(.68,"2 分钟"),(.88,"5 分钟")):
        note(x,.77,txt,10,SUB,False,"left" if x==.055 else "center")
    groups = [("早期  ·  50 分钟反向",a),("主窗  ·  50 分钟反向",b),("主窗  ·  模型 W",c),
              ("近期  ·  50 分钟反向",d),("近期  ·  模型 W",e)]
    for i,(name,r) in enumerate(groups):
        y=.72-i*.056
        box(.055,y-.024,.89,.049,"#EAF5F3" if "模型" in name else "#F1F5F8")
        note(.068,y,name,10,INK,True)
        note(.50,y,str(r[0]),10,SUB,False,"center")
        for x,n in zip((.68,.88),r[1],strict=True):
            note(x,y,f"{n:.2%}",11,BLUE,True,"center")
    note(.055,.445,"早期为 2020.01 至 2021.11，在模型训练之前，只查原有简单规则。",9,SUB)
    note(.055,.415,"主窗为 2023.12 至 2026.05，近期为 2026.06 至 2026.11。",9,SUB)
    box(.055,.387,.89,.0015,LIGHT)
    note(.055,.349,"02    50 分钟反向规则的首段和成本",13,INK,True)
    for x,txt in [(.055,"分期"),(.39,"首段判对比例"),(.78,"每条费后均值（bp）")]:
        note(x,.298,txt,10,SUB,False,"left" if x==.055 else "center")
    for y,tag,r in zip((.253,.204,.155),("早期","主窗","近期"),(a,b,d),strict=True):
        note(.055,y,tag,10,INK,True)
        note(.39,y,f"{r[2][0]:.2%}  /  {r[2][1]:.2%}",10,INK,True,"center")
        note(.78,y,f"{r[3][0]:+.2f}  /  {r[3][1]:+.2f}",10,INK,True,"center")
    note(.055,.108,"斜线前后分别为 2、5 分钟延迟。首段按全部提醒中先走对 0.20% 计。",9,SUB)
    note(.055,.078,"每端成本 7 基点。早期复核是在看过主窗之后决定，不能替代前瞻验证。",9,SUB)
    emit(fig,dest,pdf)


def run(root,folder):
    path = folder/"RG21.pdf"
    check(not path.exists(),"new document path")
    metadata = {"Title":"RG21 BTCUSDT","Author":"BTC Research","Creator":"BTC Research",
                "CreationDate":datetime(2026,12,29,tzinfo=timezone.utc)}
    with TemporaryDirectory(prefix="ny-report-") as fonts:
        local_fonts(Path(fonts))
        with matplotlib.rc_context({"pdf.fonttype":42}),PdfPages(path,metadata=metadata) as pdf:
            for render in (direction,capacity,benchmark,clock):
                render(root,folder/(render.__name__+".png"),Path(fonts),pdf)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
