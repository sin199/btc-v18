"""Portable, static research appendix for people reviewing the cells on a phone or offline."""
from datetime import datetime
from pathlib import Path
import math
import sys
import xlsxwriter
import openpyxl
import numpy as np
import pandas as pd

WIN = {"primary":"主窗","recent":"近期"}
NAME = dict(K="K 笔数翻倍",V="V 成交量翻倍",C="C 每五分钟",H="H 旧方法",U="U 去笔数特征",
            long="固定多",short="固定空",last="顺 1 分钟",fade1="逆 1 分钟",move15="顺 15 分钟",
            fade15="逆 15 分钟",flow5="顺 5 分钟主动量",counter5="逆 5 分钟主动量",best_simple="最强简单规则")
SIDE = dict(all="全部",long="看多",short="看空",up="上涨",down="下跌")
STYLE = dict(num="0",pct="0.00%",bp="0.00;[Red](0.00);0.00",price="#,##0.00",txt="General")
NAVY = "#132D45"
GREEN = "#077366"


def render(folder,dest):
    if dest.exists():
        raise FileExistsError(dest)
    book = xlsxwriter.Workbook(dest,{"strings_to_formulas":False,"strings_to_urls":False})
    book.set_properties({"title":"RG19 币安 BTCUSDT 永续模拟研究","author":"BTC research",
                         "created":datetime(2026,12,28)})
    def style(**kw):
        return book.add_format(dict(font_name="Microsoft YaHei",font_size=10,valign="vcenter",**kw))
    title = book.add_format(dict(font_name="Microsoft YaHei",font_size=14,bold=True,
                            font_color="#FFFFFF",bg_color=NAVY,valign="vcenter",indent=1))
    note = style(font_color=NAVY,bg_color="#EAF3F2",text_wrap=True,indent=1)
    top = style(bold=True,font_color="#FFFFFF",bg_color=GREEN,align="center",text_wrap=True)
    formats = {(tag,i):style(font_color=NAVY,bg_color=["#FFFFFF","#F3F7F9"][i],
            num_format=fmt,align="left" if tag=="txt" else "right",indent=1)
            for tag,fmt in STYLE.items() for i in (0,1)}
    inventory = {}
    def sheet(name,heading,subtitle,cols,rows,pinned=2):
        sh = book.add_worksheet(name)
        sh.hide_gridlines(2)
        sh.set_zoom(90)
        sh.set_tab_color(GREEN if len(inventory)%2==0 else NAVY)
        sh.set_row(0,32)
        sh.set_row(1,44)
        sh.set_row(2,33)
        sh.merge_range(0,0,0,len(cols)-1,heading,title)
        sh.merge_range(1,0,1,len(cols)-1,subtitle,note)
        sh.freeze_panes(3,pinned)
        sh.set_landscape()
        sh.fit_to_pages(1,0)
        sh.repeat_rows(0,2)
        for j,(key,width,tag) in enumerate(cols):
            sh.set_column(j,j,width)
            sh.write(2,j,key,top)
        records = [list(row) for row in rows]
        for k,row in enumerate(records,3):
            if len(row)!=len(cols):
                raise ValueError((name,k,len(row)))
            sh.set_row(k,21)
            for j,value in enumerate(row):
                tag = cols[j][2]
                if pd.isna(value):
                    value = None
                if isinstance(value,np.generic):
                    value = value.item()
                sh.write(k,j,value,formats[tag,k%2])
        sh.autofilter(2,0,len(records)+2,len(cols)-1)
        inventory[name] = records
    def read(path):
        return pd.read_csv(folder/path,float_precision="round_trip")
    def result(file):
        return read("results/"+file)
    w = ("窗口",10,"txt")
    arm = ("方法",24,"txt")
    group = ("分组",12,"txt")
    lag = ("T 后秒数",13,"num")
    n = ("提醒数",12,"num")
    paired = result("paired.csv")
    brief = paired[paired["group"].eq("all") & paired.used.eq(1) & paired.method.isin(["K","V","C","H"])].copy()
    brief["order"] = brief.method.map({"K":0,"H":1,"V":2,"C":3})
    brief = brief.sort_values(["window","order"])
    sheet("结论","RG19   |   笔数翻倍法未达 70% 方向目标",
          "币安 BTCUSDT 永续历史模拟。主窗 30 个月，近期 6 个月。快、慢档分别在决策后等 2、5 分钟，从各自收到时起观察 30 分钟。笔数法的频率达标，但两个档位正确率都低于旧方法。各表中 T 是触发分钟起点，决策在 T 后 60 秒。",
          [w,arm,n,("月均条数",14,"price"),("快档正确率",16,"pct"),("慢档正确率",16,"pct"),
           ("两档都对",14,"num"),("两档均提前且对",21,"num"),("占全部提醒",16,"pct"),
           ("两档涨跌相反",19,"num")],
          ([WIN[r.window],NAME[r.method],r.n,r.n/(30 if r.window=="primary" else 6),
            r.right_180/r.n,r.right_360/r.n,r.both_right,r.both_early,r.early_rate,r.conflict]
           for r in brief.itertuples()))
    grade = result("summary.csv")
    keep = grade[(grade["mode"]=="first") & grade.used.eq(1) & grade.lag.isin([180,360])]
    main = keep[keep.method.isin(["K","V","C","H"])].sort_values(["window","group","lag","method"])
    sheet("方向", "RG19   |   笔数翻倍能否提前判对 BTC 方向",
          "主窗为 2023 年 12 月至 2026 年 5 月，近期为随后 6 个月。T 是触发分钟起点，T 后 60 秒决策。各档首笔对各自 30 分钟后首笔。平价或缺价不算对。单位为基点，费用均按两端各自名义价值计。",
          [w,arm,group,lag,n,("判对",11,"num"),("正确率",13,"pct"),("严格提前且对",17,"num"),
           ("送达前已触线",18,"num"),("首触同向",14,"num"),("未触线",13,"num"),("有价格",11,"num"),
           ("平均毛变动",16,"bp"),("资金费支出",15,"bp"),("单边 7 bp 后",16,"bp"),("单边 15 bp 后",17,"bp"),
           ("7 bp 后为正",16,"num"),("质量标记",14,"num")],
          ([WIN[r.window],NAME[r.method],SIDE[r.group],r.lag,r.n,r.right,r.accuracy,r.early,r.pre_move,
            r.first_correct,r.no_touch,r.priced,r.gross_bp,r.funding_bp,r.net_bp,r.stress_bp,r.positive,r.flag]
           for r in main.itertuples()))
    month = result("monthly.csv")
    monthly = month[month.method.isin(["K","H","V","C"])].sort_values(["method","month"])
    rate = lambda v,z:v/z if z else None
    sheet("按月", "每月频率和两个送达档位",
          "自然月按 UTC 划分，月均目标为 20 条。两档始终使用同一批提醒。没有提醒的月份保留，正确率留空。所有档位观察长度均为 30 分钟。",
          [arm,("月份",14,"txt"),w,n,("看多",11,"num"),("看空",11,"num"),("180 秒判对",16,"num"),
           ("180 秒正确率",17,"pct"),("360 秒判对",16,"num"),("360 秒正确率",17,"pct"),
           ("两档都对",14,"num"),("两档均提前且对",21,"num"),("两档实际涨跌相反",22,"num")],
          ([NAME[r.method],r.month,WIN[r.window],r.n,r.longs,r.shorts,r.right_180,rate(r.right_180,r.n),
            r.right_360,rate(r.right_360,r.n),r.both_right,r.both_early,r.conflict] for r in monthly.itertuples()))
    grid = read("timing/summary.csv")
    grid = grid[grid.group=="all"]
    sheet("延迟","从决策完成到看到提醒，等待会影响多少",
          "等待 0 秒是假定数据、计算与传送不耗时。最少与最多判对数遍历 0 至 330 秒的所有统一等待时间。后四列在决策后等待 120 至 300 秒之间逐秒检查，多个延迟不增加样本。",
          [w,arm,n,("立即判对",14,"num"),("等 120 秒判对",17,"num"),("等 300 秒判对",17,"num"),
           ("最少判对",14,"num"),("最多判对",14,"num"),("始终对",13,"num"),("始终未对",14,"num"),
           ("时对时错",14,"num"),("两端对但中途错",21,"num")],
          ([WIN[r.window],NAME[r.method],r.n,r.right_immediate,r.right_180,r.right_360,r.min_right,r.max_right,
            r.always,r.never,r.mixed,r.interior_error] for r in grid.itertuples()))
    limits = read("limits/capacity.csv")
    sheet("筛选上限","只靠删减能否达标",
          "固定方向，假设能事先知道结果。主窗至少留 600 条，若要求多空分别达标，每侧还须至少 100 条。近期仅作描述，至少留 120 条且每侧至少一条。新增列假设每条补入的提醒两档都对。",
          [w,arm,("情景",22,"txt"),n,("最少保留",14,"num"),("两档较低值上限",21,"pct"),
           ("分侧最低值上限",21,"pct"),("70% 最多保留",18,"num"),("分侧 70% 最多保留",22,"num"),
           ("分侧至少新增",19,"num")],
          ([WIN[r.window],NAME[r.method],"实际" if r.case=="observed" else "标记全部视为对",
            r.n,r.keep_at_least,r.all_min_rate_upper,r.both_side_min_rate_upper,r.most_at_70,
            r.most_at_70_by_side,r.hypothetical_new_both_by_side] for r in limits.itertuples()))
    wav = result("coverage.csv")
    wav = wav[wav.method.isin(["H","K","C","V"]) & wav.lag.isin([180,360])]
    sheet("漏报","全部独立波段中的预警覆盖",
          "在首触分钟的首秒和末秒分别检查。提前 5 至 30 分钟能收到的同向、相反、未发三类合计等于波段总数。K、C、V 的未发继续拆解。H 为旧提醒，未发原因无同口径记录。",
          [w,arm,group,lag,("首触秒",12,"num"),("波段总数",14,"num"),("同向",12,"num"),("相反",12,"num"),
           ("未发",12,"num"),("同向覆盖率",16,"pct"),("无候选",14,"num"),("冷却拦下",15,"num"),
           ("其余未过筛",16,"num")],
          ([WIN[r.window],NAME[r.method],SIDE[r.group],r.lag,r.edge,r.waves,r.correct,r.opposite,r.miss,
            r.recall,r.no_candidate,r.suppressed,r.below_filter] for r in wav.itertuples()))
    ci = result("contrasts.csv")
    sheet("对照","七项预登记的配对比较",
          "差值为 K 减对照。共同按月有放回抽样 20,000 次，七项比较各自使用双侧 1−0.05/7 描述区间。每次重新找出最强简单规则。下界须高于零，五项 360 秒差值也须为正。",
          [("指标",23,"txt"),("对照",25,"txt"),("比例差",16,"pct"),("下界",16,"pct"),("上界",16,"pct"),
           ("360 秒比例差",20,"pct"),("下界通过",16,"txt"),("分母为零次数",19,"num")],
          (["180 秒方向" if r.metric=="right_180" else "两档均提前且对",NAME[r.other],
            r.delta,r.low,r.high,r.delta_360,"是" if r.positive else "否",r.undefined] for r in ci.itertuples()))
    detail = result("ledger.csv.gz")
    detail = detail[(detail.method=="K") & detail.lag.isin([180,360])].sort_values(["t","lag"])
    sheet("K 逐条","K 候选的实际计分与冷却记录",
          "公开历史模拟。已发和冷却分列，冷却行不计入主检验。价格单位为 USDT。时刻按 UTC 记录。±20 基点首触延迟从计划送达算起，−1 表示未触线。首触须在送达至少五分钟后发生，首触和终点均与预判同向，送达前也未触线，才算严格提前。",
          [("触发分钟 UTC",25,"txt"),("方向",12,"txt"),w,("状态",12,"txt"),lag,("首笔参考价",18,"price"),
           ("30 分钟参考价",20,"price"),("方向判对",14,"txt"),("严格提前且对",18,"txt"),("首触秒数",14,"num"),
           ("每端 7 bp 后",17,"bp"),("每端 15 bp 后",18,"bp"),("质量标记",14,"num")],
          ([pd.Timestamp(r.t,unit="ms").strftime("%Y-%m-%d %H:%M"),"多" if r.direction==1 else "空",
            WIN[r.window],"已发" if r.used else "冷却",r.lag,r.entry/100 if r.entry else None,r.end/100 if r.end else None,
            "是" if r.right else "否","是" if r.early else "否",r.hit_sec,r.net_bp,r.stress_bp,"有" if r.flag else "无"]
           for r in detail.itertuples()))
    data = read("ranking/summary.csv")
    exposure = read("exposure/overlap.csv")
    quality = data.merge(exposure[exposure.stage.eq("send")],on=["window","clock"],validate="one_to_one")
    sheet("资料敏感性","归档差异会改变已发名单吗",
          "从 38 天逐笔资料重建，232 个可核实差异分钟仅在副本中替换。保留模型权重和原成绩。原提醒可能受影响的窗口、排名变化与实际增减分别计数。H 没有使用同一组输入。",
          [w,arm,("原候选",13,"num"),("替代候选",14,"num"),("原提醒",13,"num"),("输入时段相交",18,"num"),
           ("直接特征改变",18,"num"),("排名时段相交",18,"num"),("同向历史数改变",20,"num"),
           ("更强或并列数改变",23,"num"),("少发",11,"num"),("多发",11,"num"),("反向",11,"num"),("替代提醒",14,"num")],
          ([WIN[r.window],NAME[r.clock],r.old_eligible,r.new_eligible,r.sent,r.input_window,r.feature_changed,
            r.prior_pool_exposure,r.sent_prior_diff,r.sent_ge_diff,r.removed,r.first_added,r.reversed,r.alt_sent]
           for r in quality.itertuples()))
    why = {"new_candidate":"恢复完整历史后新增候选","new_prior":"历史中增加一条同向强候选",
           "changed_prior":"旧候选强度变化","released_by_prior_removal":"先前提醒被筛掉，解除冷却"}
    status = {"send":"已发","rank":"排名未过","cooldown":"冷却"}
    sheet("变化来源","一条历史候选如何影响两个对照方法",
          "UTC 均为分钟起点。强候选数表示过去 120 天同向且强度不弱于当前的候选数，达到 48 条则跳过。新增时点旧数为空。仅说明资料差异，不对替代名单计分。",
          [arm,("影响时点 UTC",25,"txt"),("原状态",16,"txt"),("替代状态",16,"txt"),
           ("原强候选数",17,"num"),("替代强候选数",19,"num"),("原因",36,"txt"),
           ("直接来源 UTC",25,"txt"),("相隔分钟数",16,"num")],
          ([NAME[r.clock],r.utc,status.get(r.old,"无候选"),status[r.new],r.ge_old,r.ge_new,why[r.cause],
            r.trigger_utc,r.delay_minutes] for r in read("ranking/causes.csv").itertuples()))
    book.close()
    # Independent reader checks every exported data cell and rejects formulas and hidden tabs.
    review = openpyxl.load_workbook(dest,read_only=True,data_only=False)
    if list(inventory)!=review.sheetnames:
        raise ValueError("tabs")
    count = 0
    for sheet in review:
        if sheet.sheet_state!="visible":
            raise ValueError("sheet visibility")
        for i,(got,want) in enumerate(zip(sheet.iter_rows(min_row=4,values_only=True),inventory[sheet.title],strict=True)):
            for a,b in zip(got,want,strict=True):
                count += 1
                if pd.isna(b):
                    equal = a is None
                elif isinstance(b,str):
                    equal = a==b and not a.startswith("=")
                else:
                    equal = a is not None and math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-12)
                if not equal:
                    raise ValueError((sheet.title,i,a,b))
    print({"sheets":len(inventory),"validated_cells":count,"data_rows":sum(map(len,inventory.values()))})
    review.close()


if __name__=="__main__":
    render(*map(Path,sys.argv[1:]))
