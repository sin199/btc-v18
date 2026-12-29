"""Phone chart and static audit workbook for the chronological control."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import pandas as pd
from .base import check,dump
from .book import LABELS,local,normalize,make,verify_workbook


def read(root,name):
    return pd.read_csv(root/"chronology-results"/name)


def tables(root):
    tabs=[]
    def add(title,desc,df,spec):
        headers=[]
        types=[]
        data=[]
        for item in spec.split():
            key,label,*kind=item.split("/")
            types.append(kind[0] if kind else "s")
            headers.append(label)
            col=df[key]
            if key in ("side","group","window"):
                col=col.map(lambda s:{1:"多",-1:"空"}.get(s,LABELS.get(s,s)))
            if key=="lag":
                col=(col-60)//60
            data.append(col)
        body=pd.concat(data,axis=1)
        values=[[normalize(a) for a in r] for r in body.itertuples(index=False,name=None)]
        check(len(set(headers))==len(headers) and values,title)
        tabs.append((title,desc,headers,types,values))
    notes=[
        ("结论","主窗未达七成","同向后续触发 Q60 没有在主窗改善原 P60 的多空方向。两档下四个区间都跨零。"),
        ("原组 P","全部通过排名者","按原时钟和原方向锁定。较晚有没有触发都保留。U 是旧日历，本轮逐时点与 P60 相同。"),
        ("后组 Q","收到新触发才有决定","未通过排名的同侧、同触发组合，从同半年内 60 分钟至 7 天前的 P 中认领最近未用者。"),
        ("冷却","P60 与 Q60 各自计时","各自每次保留后须过 60 分钟才能再保留。Q 被挡也消耗认领。按各自真实候选时点评价。"),
        ("归因","三个时点都存在才计","较早对照的入选依赖后来通过排名。完整配对仅作回看，不能提前识别这批时点。"),
        ("方向","从模拟收到再看半小时","入口与终点各取十秒内第一笔。平价和缺价均记未对。收到时间为判断后等 2 或 5 分钟。"),
        ("基线","逆 60 分钟","方向与此前 60 分钟的涨跌相反。分组跟随候选原方向。同一时点的基线可能相反。"),
        ("费用","按两端名义市值","每端各 7 或 15 基点，加实际历史资金费。正的资金费为支出。只作统一对账。"),
        ("样本","UTC 月份","2023.12 至 2026.05 主窗，2026.06 至 11 月近期单列。回放非盲测。表内中文时间为北京时间。"),
        ("区间","四个主比较","按相同月份重抽 20,000 次，目标为 Q60 减 P60，多空和两档各 98.75% 区间。"),
        ("波段","分母为独立波段","回查触线前 5 至 30 分钟，错向和未发都算漏报。触线分钟分别取第 0 和 59 秒。"),
        ("复核","保留冷却及无配对记录","在途标记、回看分组及实际成交信息没有参与判向。仅使用截至 2026 年 11 月的历史模拟。")]
    add("结论与口径","RG22   /   BTCUSDT 永续      时间正序复核",pd.DataFrame(notes,columns=["k","m","v"]),
        "k/项目 m/方式/l v/解释/w")
    head="window/分期 side/方向 lag/等候分钟/i "
    add("主比较","各组按自身发出时刻统计。差为后续触发减原通过者，只有主窗分侧给出区间。",read(root,"contrasts.csv"),
        head+"p/原组次数/i p_right/原组答对/i p_rate/原组正确率/p q/后组次数/i q_right/后组答对/i q_rate/后组正确率/p "
        "delta/正确率之差/p lo/下限/p hi/上限/p usable/有效重抽/i empty/空分母/i")
    for stem,title in [("summary","各组成本"),("monthly","逐月方向")]:
        df=read(root,stem+".csv")
        add(title,"过冷却的 P60 与 Q60 可按时间先后识别。P 和 Q 时点可能相互重叠。均值按有价单独列。",df,
            head+("month/月份 " if stem=="monthly" else "")+"method/组别 n/次数/i right/答对/i accuracy/正确率/p "
            "fade_right/基线对/i baseline/基线正确率/p agree/同基线/i silent/基线无方向/i missing/缺价/i flat/平价/i "
            "priced/估价次数/i charged/跨资金费/i gross/毛基点/f funding/资金费/f net/每端七基点后/f stress/每端十五后/f "
            "fade_net/基线七基点后/f suspect/端点标记/i day_mismatch/整日标记/i")
    add("同一批触发","按通过者配对，三种判断严格共用同一组原触发。未冷却，仅用于解释时间选择。",pd.read_csv(
        root/"chronology-context/common.csv"),head+"passes/全部原触发/i earlier/有早对照/i later/有后触发/i n/两者都有/i "
        "earlier_right/较早答对/i right/原组答对/i later_right/后组答对/i")
    add("正序配对","冷却前。只看认领成功的配对。事前不知道哪条 P 会被认领，不能将此表当成发信结果。",
        read(root,"matched.csv"),head+"n/配对数/i p_right/原对/i q_right/后对/i both/全对/i neither/全错/i "
        "p_only/仅原对/i q_only/仅后对/i age_median/间隔中位分钟/f kept_both/都过冷却/i delta/正确率之差/p")
    add("波段覆盖","所有波段均计入。不同延迟和触线时刻回查同一批波段，不能累加。",
        read(root,"coverage.csv"),"window/分期 method/组别 lag/等候分钟/i group/波段 edge/触线秒/i total/波段数/i "
        "aligned/提前同向/i opposite/发反/i no_alert/没有提醒/i missed/合计漏报/i recall/覆盖率/p")
    records=read(root,"ledger.csv.gz").sort_values(["t","lag"]).copy()
    records["decided"]=local(records.t+60000)
    records["receipt"]=local(records.t+records.lag*1000)
    records["initial"]=local(records.anchor+60000).where(records.arm=="Q")
    records["fade"]=records.fade60.map({1:"多",-1:"空",0:"无"})
    records["px"]=records.entry.replace(0,float("nan"))/100
    records["last"]=records.end.replace(0,float("nan"))/100
    records["first"]=local(records.entry_ms).where(records.entry_ms!=0)
    add("逐条模拟","筛选「过冷却」等于 1 可查看 P60 或 Q60。原组判断时间为空的行是 P 自身。",records,
        head+"arm/组别 kept/过冷却/i decided/判断时间/t receipt/计划收到/t first/入口首笔/t px/入口价格/m last/半小时价格/m "
        "right/是否正确/i initial/对应原组判断/t age/相隔分钟/i clocks/时钟 fade/基线方向 fade_right/基线正确/i gross/毛基点/f "
        "funding/资金费/f net/每端七基点后/f stress/每端十五后/f suspect/端点标记/i day_mismatch/整日标记/i "
        "t/当前时间戳/u anchor/原时间戳/u")
    links=pd.read_csv(root/"chronology-context/anchors.csv.gz")
    for col in ("earlier","later","t"):
        links[col+"_at"]=local(links[col].fillna(0).astype("int64")+links.lag*1000).where(links[col].notna())
    add("前后逐条","按同一个通过时点查两侧。空白表示相应对照没有出现。三方是否答对仅供回看。",links,
        head+"t_at/原组计划收到/t complete/三方齐全/i earlier_at/较早对照收到/t later_at/后组计划收到/t "
        "earlier_right/较早答对/i right/原组答对/i later_right/后组答对/i minutes_before/早几分钟/i "
        "minutes_after/晚几分钟/i kept/原组过冷却/i later_kept/后组过冷却/i t/原组时间戳/u")
    return tabs


def figure(root,output):
    from .figures import sheet,emit,header,FONT,INK,SUB,GREEN,RED,BLUE,LIGHT
    from fontTools.ttLib import TTFont
    current=read(root,"contrasts.csv").set_index(["window","side","lag"])
    cross=pd.read_csv(root/"chronology-context/common.csv").set_index(["window","side","lag"])
    waves=read(root,"coverage.csv").set_index(["window","method","lag","edge","group"])
    costs=read(root,"summary.csv").set_index(["window","method","lag","side"])
    with TemporaryDirectory() as tmp:
        folder=Path(tmp)
        for weight in ("Regular","Bold"):
            with TTFont(FONT/f"NotoSansCJK-{weight}.ttc",fontNumber=2) as face:
                face.save(folder/(weight+".ttf"))
        fig,rect,text=sheet(folder,"等到下一次同向触发，方向更准吗？",
            "原组通过排名，后组等同向同类但未过排名的触发。收到后 30 分钟严格同向才算对。","主窗   2023.12 – 2026.05")
        header(rect,text,.827,"01","原组与后续触发组各自冷却 60 分钟")
        a=current.loc["primary","all",180]
        text(.055,.788,f"原组 {int(a.p):,} 次，后组 {int(a.q):,} 次。每月平均 {a.p/30:.1f} 和 {a.q/30:.1f} 次。",10.6,SUB)
        for x,title in zip([.065,.37,.55,.726,.934],["方向 · 等候","原组","后组","差值","后组答对"],strict=True):
            text(x,.744,title,10,SUB,False,"right" if x>.1 else "left")
        for i,(s,lag) in enumerate([("long",180),("long",360),("short",180),("short",360)]):
            row=current.loc["primary",s,lag]
            y=.704-.042*i
            if i%2==0:
                rect(.055,y-.019,.89,.038,"#F0F5F6")
            txt=("多" if s=="long" else "空")+f"  ·  {(lag-60)//60} 分钟"
            text(.065,y,txt,11,INK,True)
            text(.37,y,f"{row.p_rate:.2%}",11,INK,False,"right")
            text(.55,y,f"{row.q_rate:.2%}",11,INK,True,"right")
            text(.726,y,f"{row.delta*100:+.2f}",11,RED if row.delta<0 else GREEN,True,"right")
            text(.934,y,f"{int(row.q_right)} / {int(row.q)}",10.5,INK,False,"right")
        text(.055,.533,"差值以百分点计。四个 98.75% 区间都跨过零，两组都没达到多空各 70%。",10,SUB)
        header(rect,text,.475,"02","为什么回看时，较早的空头好像更准")
        triplet=cross.loc["primary","short",360]
        text(.055,.438,f"只看前后都有对照的 {int(triplet.n):,} 个原触发。等候 5 分钟，冷却前。",10.5,SUB)
        for i,(title,key,col) in enumerate([("较早对照","earlier_right",BLUE),("原触发","right",INK),("后续触发","later_right",GREEN)]):
            y=.393-i*.041
            n=int(triplet[key])
            text(.055,y,title,10.8,INK,True)
            rect(.228,y-.007,.464,.014,LIGHT)
            rect(.228,y-.007,.464*n/triplet.n,.014,col)
            text(.94,y,f"{n:,} 次答对    {n/triplet.n:.2%}",10.4,INK,True,"right")
        text(.055,.267,"要等原触发出现，才知道较早对照是哪一条。这批对照无法在当时选出。",10.3,SUB)
        header(rect,text,.213,"03","近期空头有所回升，漏报仍多")
        row=current.loc["recent","short",360]
        z=costs.loc["recent","Q60",360,"short"]
        w=waves.loc["recent","Q60",360,0,"down"]
        text(.055,.171,f"2026 年 6 至 11 月，后组空头慢档答对 {int(row.q_right)}/{int(row.q)} 次，正确率 {row.q_rate:.2%}。",10.6,INK)
        text(.055,.133,f"每端计 7 基点及历史资金费，半小时平均净变化 {z.net:.2f} 基点。",10.6,INK)
        text(.055,.095,f"另按下行波段看，提前 5 至 30 分钟报对 {int(w.aligned)}/{int(w.total):,} 段，漏 {int(w.missed):,} 段。",10.6,INK)
        emit(fig,output,None)


def run(root,dest):
    check(not dest.exists(),"fresh output")
    dest.mkdir()
    file=dest/"RG22-chronology.xlsx"
    figure(root,dest/"chronology.png")
    make(file,tables(root))
    result=verify_workbook(file,tables(root))
    dump(result,dest/"check.json")
    print(result)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
