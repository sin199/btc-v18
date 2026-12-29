"""Generate a phone and desktop audit workbook with static values. No macros or links."""
from datetime import datetime
import math
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd
import openpyxl
import xlsxwriter

from .base import check,dump

LABELS={"primary":"主窗","recent":"近期","all":"全部","long":"多","short":"空","up":"上涨","down":"下跌",
        "clean":"无资料标记","right":"半小时方向","first":"首段方向","lead":"严格提前","joint":"首段且终点",
        "conditional_first":"明确后的方向","untied":"明确首触","end":"仅终点","early":"终点及严格提前",
        "fixed":"沿用方向","free":"事后可选方向","touch":"有首触","none":"未触线","tie":"同秒双触"}


def local(t):
    return pd.to_datetime(t,unit="ms",utc=True).dt.tz_convert("Asia/Shanghai").dt.strftime("%Y-%m-%d %H:%M:%S.%f").str[:-3]


def tables(root):
    def data(path):
        return pd.read_csv(root/path)
    def combo(file):
        one=data("results/"+file).assign(stage="判向")
        two=data("timing-results/"+file).assign(stage="选时")
        return pd.concat([one,two],ignore_index=True)
    tabs=[]
    def add(title,desc,table,layout):
        headers,styles,values=[],[],[]
        for spec in layout.split():
            key,label,*options=spec.split("/")
            style=options[0] if options else "s"
            v=table[key]
            if key in ("window","group","goal","metric","side_rule"):
                v=v.map(lambda x:LABELS.get(x,x))
            if key=="goal":
                v=v.replace({"首段且终点":"双档分项达标"})
            headers.append(label)
            styles.append(style)
            values.append(v)
        view=pd.concat(values,axis=1)
        output=[[normalize(v) for v in row] for row in view.itertuples(index=False,name=None)]
        check(output and len(headers)==len(set(headers)),"empty sheet or duplicate header")
        tabs.append((title,desc,headers,styles,output))

    overview=[
        ("结论","两项均未通过","X 加指数判断方向。Z 用两个分数之和挑时点，沿用原方向。"),
        ("目标","先看方向与首段","月均 20 次。半小时多空各 70%，首段按全部提醒计也要达到 70%。"),
        ("分期","互不相加","主窗为 2023.12 至 2026.05，近期为 2026.06 至 11 月。历史重复使用。"),
        ("延迟","从判断结束起算","相同提醒模拟等 120 或 300 秒收到，逐秒页涵盖中间全部整数秒。"),
        ("半小时","以收到时为起点","以两端各十秒内首笔衡量方向，平价不算对。未设真实退出策略。"),
        ("首段","先触同向 0.20%","未触线和同秒双触均算未判对。明确后正确率仅在方向可分时计算。"),
        ("严格提前","限制已经起动的机会","T 至收到前未先触线，收到后第 300 至 1799 秒第一次触线且方向对。"),
        ("漏报","独立波段为分母","只认触线前 5 至 30 分钟到达的同向提醒。漏报含反向、沉默、无候选。"),
        ("成本","基点，100 基点等于 1%","模拟扣除资金费与双端成本。7 或 15 是单边基点。空格为缺价或不适用。"),
        ("X 与 B","判向实验","B 去掉新增指数输入。B_on_X 在 X 的时点换方向。D 把指数多延迟三分钟。"),
        ("O 与 F","选时对照","O 用 X 的时点与旧方向。F 用过去一小时振幅选时。U 包含全部候选。"),
        ("ZB 与 ZD","选时对照","ZB 无额外指数，ZD 的指数多晚三分钟。X_on_Z 在 Z 的时点换 X 方向。"),
        ("稳定性","一次提醒只算一次","181 秒等权仅是场景。两端都对但中途判错，列在中途失效。"),
        ("上限","只供排除不可能","事后可知答案。换入、删除与总改动分别取最小值，不可相加。"),
        ("毫秒上限","逐条挑最有利时刻","每条可选不同延迟。固定名单和方向，仅看半小时。实际不能知道未来价格。"),
        ("统一延迟","上限不一定可达到","固定延迟时，把每一秒内的两端价格分别放宽。保留数假设看完答案再删除。"),
        ("时间","筛选与逐条复核","分月均按 UTC。逐条页用北京时间，T 是触发分钟起点的 UTC 毫秒。")]
    tabs.append(("先读","BTCUSDT  ·  RG22  /  仅历史模拟    先看两档，再查多空、首段、成本和漏报",
                 ["内容","口径","怎样读"],["s","l","w"],overview))
    scores=combo("summary.csv")
    scores["wait"]=scores.lag-60
    scores["touched"]=scores.untied/scores.n
    core=["X","B_on_X","O","F","Z","U"]
    brief=scores[(scores.method.isin(core))&(scores.group=="all")&scores.lag.isin([180,360])].copy()
    brief["order"]=brief.method.map({k:i for i,k in enumerate(core)})
    brief["freq"]=brief.n/brief.window.map(dict(primary=30,recent=6))
    prefix="window/分期 method/方法 wait/延迟秒/i "
    show="n/提醒/i right_rate/半小时正确/p first_rate/首段正确/p lead_rate/严格提前/p "
    extra="right/半小时对数/i first/首段对数/i opposite/首段反向/i no_hit/未触线/i tie/同秒双触/i "
    add("两档对比","两种延迟用同一名单。分母包含没有触线的提醒。",brief.sort_values(["window","order","lag"]),
        prefix+"freq/月均/m "+show+"touched/明确首触/p conditional_first/明确后正确/p "+extra+
        "lead/提前且对/i joint/首段且终点/i net/费后7基点/f stress/费后15基点/f")
    add("分侧和成本","多空分别计算。无资料标记仅为敏感性对照。成本按每端名义价格计。",scores,
        "stage/阶段 "+prefix+"group/分组 "+show+extra+
        "lead/提前且对/i joint/两项都对/i eligible/有提前机会/i gross/毛基点/f funding/资金费基点/f "
        "charged/跨费次数/i net/费后7基点/f stress/费后15基点/f active_net/主动成交费后7/f "
        "active_misses/主动缺价/i flag/资料标记数/i")
    month=combo("monthly.csv")
    month["wait"]=month.lag-60
    add("分月","UTC 月。空白比率表示零分母。",month,
        "stage/阶段 month/月份 "+prefix+show+"up/多/i down/空/i "+extra+"lead/严格提前条数/i net/费后7基点/f")
    common=combo("common.csv")
    add("两档交集","同一条在两档同时判对，比两个准确率取平均更严格。",common,
        "stage/阶段 window/分期 method/方法 n/提醒/i both_right/半小时都对/i both_first/首段都对/i "
        "both_lead/严格提前都对/i both_joint/四项都对/i both_joint_lead/四项且提前/i "
        "changed_first/首触相反/i first_went_wrong/先对后反/i first_was_wrong/先反后对/i")
    grid=data("seconds-results/summary.csv")
    add("送达稳定性","同一条提醒在 120 至 300 秒逐秒模拟。中途失效是两端都对的子集。",grid,
        "window/分期 method/方法 group/分组 metric/评估项 n/提醒/i uniform_rate/逐秒等权/p always/始终对/i "
        "never/从未对/i mixed/随延迟改变/i both/两端都对/i interior_error/中途失效/i min_correct/单秒最少对/i "
        "max_correct/单秒最多对/i missing/组合缺价/i net/等权费后7基点/f stress/等权费后15基点/f")
    seconds=data("seconds-results/grid.csv.gz")
    add("每秒明细","延迟从判断结束起算。各行复用同一组提醒。",seconds,
        prefix+"group/分组 n/提醒/i right/半小时对数/i first/首段对数/i lead/严格提前条数/i "
        "untied/明确触线/i eligible/有提前机会/i joint/两项都对/i priced/有价/i net/费后7基点/f")
    bounds=data("seconds-results/bounds.csv")
    bounds["cap"]=bounds[["always_max_70","n"]].min(axis=1)
    add("逐秒上限","事后知道答案。每项单独计算，条数以现有样本数为限。空格表示可选条数不足。",bounds,
        "window/分期 method/方法 metric/评估项 side_rule/改向权限 n/时点数/i need/所需条数/i "
        "always_available/可全时正确/i cap/七成下最多条数/i always_top_rate/足量始终对上限/p "
        "equal_top_rate/足量等权上限/p")
    add("毫秒上限","每条独立挑最有利的延迟，只看半小时方向。统一毫秒列是同一延迟的偏宽上限。",data("millis-results/ceiling.csv"),
        "window/分期 method/方法 group/分组 n/提醒/i need/七成需对/i common_sec/统一整秒最多对/i "
        "common_bin_upper/统一毫秒对数上限/i per_alert_sec/逐条整秒最多对/i per_alert_ms/逐条毫秒最多对/i "
        "max_rate/逐条毫秒上限/p extra/毫秒多出/i unreachable/始终判错/i shortfall/七成还缺/i "
        "keep_common/统一整秒最多留/i keep_bin_upper/统一毫秒保留上限/i keep_individual/逐条最多留/i")
    add("多空同时达标","两侧各达七成。用同一延迟时，多空不能各自挑不同的最佳秒数。",data("millis-results/sides.csv"),
        "window/分期 method/方法 quota/所需条数/i total/已发条数/i min_each/单侧样本下限/i "
        "minimum_side_shortfall/逐条改时至少还缺/i common_keep/统一整秒最多留/i "
        "common_ms_upper/统一毫秒保留上限/i independent_keep/逐条毫秒最多留/i")
    tests=pd.concat([data("comparison/paired.csv").rename(columns={"x_rate":"rate"}).assign(method="X"),
                     data("timing-results/paired.csv").rename(columns={"z_rate":"rate"}).assign(method="Z")])
    tests["wait"]=tests.lag-60
    tests["family"]=tests.primary.map({1:"主比较",0:"描述"})
    add("配对区间","整月配对重抽两万次。差为方法减对照。level 展示绝对值。",tests.sort_values("primary",ascending=False),
        prefix+"family/范围 metric/评估项 reference/对照 rate/方法正确率/p other_rate/对照正确率/p "
        "estimate/差或水平/p low/区间下限/p high/区间上限/p confidence/置信水平/p usable/有效重抽/i")
    cov=pd.concat([data("coverage/coverage.csv").assign(stage="判向"),
                   data("timing-results/coverage.csv").assign(stage="选时")])
    cov["wait"]=cov.lag-60
    add("独立波段","首触分钟取 0 秒或 59 秒。漏报包含先报反向、日历内沉默以及日历外未报。",cov,
        "stage/阶段 "+prefix+"edge/触线秒/i group/波段方向 total/全部波段/i possible/日历覆盖/i aligned/同向/i "
        "opposite/反向/i silent/沉默/i outside/日历外/i missed/漏报/i recall/覆盖率/p")
    add("换时点下界","旧方向固定。双档分项达标要求两档均满足首段整体和终点多空各七成。",data("distance/distance.csv"),
        "window/分期 from_gate/起始方法 goal/要求 pool/候选数/i current/当前提醒/i needed/所需条数/i "
        "max_calls/事后最多/i possible/有可行解/i min_add/至少换入/i min_drop/至少删除/i min_churn/至少改动/i")
    add("手算核对","两档首段总正确数不足所需时，仅换时点不可行。严格提前为加严情景。",data("distance/necessary.csv"),
        "window/分期 from_gate/起始方法 goal/要求 need_each/每档所需/i pool2/全体快档对/i pool5/全体慢档对/i "
        "kept2/名单快档对/i kept5/名单慢档对/i gap2/快档还缺/i gap5/慢档还缺/i "
        "double_outside/名单外都对/i addition_floor/至少加入/i upper_one_lag/单档上限/i enough/单档数量够/i")
    raw=combo("ledger.csv.gz")
    raw=raw[raw.lag.isin([180,360])&raw.method.isin(["X","Z"])].sort_values(["t","method","lag"]).copy()
    raw["wait"]=raw.lag-60
    raw["decision"]=local(raw.t+60000)
    raw["receipt"]=local(raw.t+1000*raw.lag)
    raw["print"]=local(raw.entry_ms)
    raw["direction"]=raw.d.map({1:"多",-1:"空"})
    raw["px"]=raw.entry/100
    raw["last"]=raw.end/100
    raw["when"]=raw.hit_sec.where(raw.hit_sec>=0)
    raw["move"]=np.select([raw["first"]==1,raw.opposite==1,raw.tie==1],["先对","先反","同秒双触"],default="未触")
    alert=data("seconds-results/alerts.csv.gz")
    raw=raw.merge(alert[["t","method","first_hits","right_hits"]],on=["t","method"],validate="m:1")
    add("逐条核对","X 和 Z。时间为北京。第一个成交价格以 USDT 表示。右侧附 181 秒中正确的次数。",raw,
        "window/分期 method/方法 decision/作出判断/t receipt/模拟收到/t wait/延迟秒/i direction/方向 print/入口首笔/t "
        "px/入口价格/m last/半小时价格/m right/终点正确/i move/首段方向 when/触线距离秒/i "
        "pre_move/送达前先动/i lead/严格提前/i gross/毛基点/f net/费后7基点/f stress/费后15基点/f "
        "first_hits/首段正确秒数/i right_hits/终点正确秒数/i flag/资料标记/i t/UTC毫秒/u")
    return tabs


def normalize(value):
    if pd.isna(value):
        return None
    if isinstance(value,(bool,np.bool_,np.integer)):
        return int(value)
    if isinstance(value,np.floating):
        return float(value)
    return value


def make(dest,tabs):
    check(not dest.exists(),"new workbook")
    book = xlsxwriter.Workbook(dest,{"strings_to_urls":False,"strings_to_formulas":False})
    book.set_properties({"title":"RG22 BTCUSDT 指数判向与送达复核","author":"BTC Research",
                         "created":datetime(2026,12,29)})
    def style(**opts):
        return book.add_format(dict(font_name="Microsoft YaHei",font_size=10,valign="vcenter",
                                    font_color="#183044",**opts))
    title = book.add_format(dict(font_name="Microsoft YaHei",font_size=11,bold=True,
                                 valign="vcenter",font_color="#FFFFFF",bg_color="#112C3B",indent=1))
    head = book.add_format(dict(font_name="Microsoft YaHei",font_size=10,bold=True,valign="vcenter",
                                font_color="#FFFFFF",bg_color="#11675F",align="left",indent=1))
    kinds = dict(i="0",u="0",p="0.00%",f="#,##0.0000",m="#,##0.00")
    styles = {(key,i):style(bg_color=("#F1F6F7","#FFFFFF")[i],indent=1,
                            align="right" if key in kinds else "left",num_format=kinds.get(key,"General"))
              for key in [*kinds,"n","l","s","t","w"] for i in [0,1]}
    widths = dict(i=14,u=21,p=17,f=19,m=18,l=36,t=32,s=19,n=29,w=99)
    for number,(name,desc,cols,types,rows) in enumerate(tabs):
        sheet = book.add_worksheet(name)
        sheet.hide_gridlines(2)
        sheet.set_tab_color("#10756B" if number<4 else "#365877")
        sheet.set_zoom(90)
        sheet.merge_range(0,0,0,len(cols)-1,desc,title)
        sheet.set_row(0,32)
        sheet.set_row(1,26)
        sheet.set_default_row(21)
        if number==0:
            sheet.set_default_row(26)
        sheet.freeze_panes(2,1 if not number else 2)
        if number:
            sheet.autofilter(1,0,1+len(rows),len(cols)-1)
        for j,(text,k) in enumerate(zip(cols,types,strict=True)):
            sheet.set_column(j,j,max(widths[k],2*len(text)+5))
            sheet.write_string(1,j,text,head)
        for i,row in enumerate(rows):
            for j,(v,k) in enumerate(zip(row,types,strict=True)):
                sheet.write(i+2,j,v,styles[k,i%2])
        sheet.set_landscape()
        sheet.repeat_rows(0,1)
        sheet.fit_to_pages(1,0)
    book.close()


def verify_workbook(dest,tabs):
    with ZipFile(dest) as z:
        check(z.testzip() is None and not any("externalLink" in n for n in z.namelist()),"package")
    book = openpyxl.load_workbook(dest,read_only=True,data_only=False)
    check(book.sheetnames==[k[0] for k in tabs],"tab order")
    total = 0
    sizes = {}
    for name,desc,cols,_,rows in tabs:
        sheet = book[name]
        data = sheet.iter_rows(values_only=True)
        check(next(data)[0]==desc and list(next(data))==cols,name)
        for row,test in zip(rows,data,strict=True):
            for x,y in zip(row,test,strict=True):
                if isinstance(x,float):
                    check(y is not None and math.isclose(x,y,rel_tol=1e-12,abs_tol=1e-10),(name,x,y))
                else:
                    check(x==y,(name,x,y))
                total += 1
        sizes[name] = len(rows)
    book.close()
    return dict(checked_cells=total,sheets=sizes,errors=0)


def run(root,dest,report):
    tabs = tables(root)
    make(dest,tabs)
    result = verify_workbook(dest,tables(root))
    dump(result,report)
    print(result)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
