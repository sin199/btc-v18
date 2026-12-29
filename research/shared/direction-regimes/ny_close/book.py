"""Build a static, filterable Chinese audit workbook. Check the serialized cells on readback."""
from datetime import datetime
import math
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd
import openpyxl
import xlsxwriter

from .design import check, dump

NAMES = {"earlier":"早期复核","trend50":"顺 50 分钟","end_ok":"终点方向",
         "first_ok":"先走对","lead_ok":"严格提前","primary":"主窗","recent":"近期","W":"价格与主动成交 W","P":"价格 P","R":"迟到重算 R",
         "trend15":"顺 15 分钟","fade15":"逆 15 分钟","fade50":"逆 50 分钟","long":"看多",
         "short":"看空","all":"全部","clean":"排除异常时点","up":"上涨","down":"下跌",
         "coin":"随机方向期望","best_same":"同点最强基线","best_including_clock":"含提前一小时对照的最强基线",
         "earlier_clock":"14:50 对照","level":"绝对水平","right":"终点方向","lead":"严格提前",
         "first_correct":"先走对","first":"首笔","aggressive":"按主动方向",
         "end":"终点方向","touch":"先走对","advance":"严格提前","abs_bp":"绝对变化（bp）",
         "signed_bp":"按 W 方向（bp）","trades":"总笔数","btc":"数量（BTC）","pre15":"15 点前",
         "post15":"15 点后","pre16":"16 点前","post16":"16 点后","delta15":"15 点后减前",
         "delta16":"16 点后减前","difference":"两时段变化之差",
         "activity":"提前机会","direction":"机会中的方向","joint":"终点与首段同时"}
SIGN = {1:"多",-1:"空",0:"沉默"}


def stamp(x):
    return pd.to_datetime(x,unit="ms",utc=True).dt.tz_convert("Asia/Shanghai").dt.strftime(
        "%Y-%m-%d %H:%M:%S.%f").str[:-3]


def tables(root):
    folder = root/"results"
    def data(name):
        return pd.read_csv(folder/name,keep_default_na=True)
    def add(title,desc,frame,columns):
        headers,styles,values = [],[],[]
        for piece in columns.split():
            name,label,*kind = piece.split("/")
            k = kind[0] if kind else "s"
            series = frame[name]
            if k=="l":
                series = series.map(lambda v:NAMES.get(v,v))
                if name in ("method","reference","source"):
                    series = series.replace({"看多":"恒多","看空":"恒空"})
            headers.append(label)
            styles.append(k)
            values.append(series.rename(name))
        tab = pd.concat(values,axis=1)
        rows = [[normalize(x) for x in row] for row in tab.itertuples(index=False,name=None)]
        check(len(rows)>0 and len(headers)==len(set(headers)),title)
        tabs.append((title,desc,headers,styles,rows))
    tabs = []
    summary = data("summary.csv")
    primary = summary[(summary.clock=="15:50")&(summary.method=="W")&
                      (summary.group=="all")&(summary.window=="primary")]
    fast,slow = (primary[primary.lag==k].iloc[0] for k in (180,360))
    def fraction(r,num,den):
        return f"{int(r[num])}/{int(r[den])} · {r[num]/r[den]:.2%}" if r[den]>0 else "无分母"
    entries = [
      ("主窗频率",f"{int(fast.sent)} 条",f"月均 {fast.sent/30:.2f} 条","2023 年 12 月至 2026 年 5 月，UTC 共 30 个月"),
      ("主窗指标","2 分钟收到","5 分钟收到","同一名单在收盘后 2、5 分钟收到"),
      ("半小时方向",fraction(fast,"right","sent"),fraction(slow,"right","sent"),"对所有已发判断计分，缺价和同价不算对"),
      ("首段要求","固定 0.20%","两档都测","收到后半小时内，先到达预测一侧才算对"),
      ("20 基点先走对",fraction(fast,"first_correct","sent"),fraction(slow,"first_correct","sent"),"全部提醒为分母。20 基点等于 0.20%"),
      ("明确触线的子集",fraction(fast,"first_correct","decisive"),fraction(slow,"first_correct","decisive"),"事后才知道哪些会明确触线"),
      ("严格提前",fraction(fast,"lead","sent"),fraction(slow,"lead","sent"),"送达前未先动，正确首触至少在收到 5 分钟以后"),
      ("每端 7 基点",f"{fast.net_bp:+.2f} bp",f"{slow.net_bp:+.2f} bp","含历史资金费，价格按当时首笔取值"),
      ("每端 15 基点",f"{fast.stress_bp:+.2f} bp",f"{slow.stress_bp:+.2f} bp","压力成本情形，均值只含有价记录"),
      ("日历", "15:50 纽约时间","对照 14:50","周一至周五，含假日。两组绝不拼接"),
      ("迟到重算", "原判断 W", "晚五分钟 R","同一组入口比较。R 没有改动原始判断"),
      ("近期","2026 年 6 月","至 11 月","历史重复研究，近期另列，未使用前瞻封存"),
      ("计时","T 为触发分钟起点","一分钟后判断","逐条页为北京时间。年月统计一律 UTC"),
      ("账户", "无", "无", "只做历史模拟，不能代表真实到达、成交或个人离场"),
      ("同时达标页","主窗每侧至少 100 条","近期每侧至少 20 条","终点要求分侧达标。首段和严格提前按全体计算。各项均为 70%"),
      ("早期复核","2020 年 1 月","至 2021 年 11 月","早于 W 训练。另查 50 分钟反向规则，未合并样本"),
      ("资料", "币安 BTCUSDT", "USDⓈ-M 永续","来源、代码和复核表均在同一公开研究分支")]
    notes = pd.DataFrame(entries,columns=["a","b","c","d"])
    add("先看这里","RG21 · 纽约下午 4 点前的 BTC 方向模拟，所有数字均可在后续页回查",notes,
        "a/检查项/n b/快档或口径/n c/慢档或范围/n d/说明/w")
    base = "window/分期/l clock/纽约时钟 method/方法/l lag/从T起秒数/i group/分组/l "
    add("方向与首段","正确率按已发提醒计算。条件正确率单列，不能事先筛出会触线的日期。",
        summary[summary.lag.isin([180,360])],
        base+"sent/已发/i right/终点对/i accuracy/终点率/p first_correct/首先对/i "
        "first_opposite/首先反/i no_touch/未触/i tie/同秒双触/i no_entry/缺入口/i "
        "touch_per_signal/首段占全部/p decisive/明确触线/i conditional/条件正确率/p "
        "pre_move/送达前先动/i lead/严格提前对/i early/还需终点对/i")
    cal = data("monthly.csv")
    cal = cal[cal.method=="W"].copy()
    for k in ["180","360"]:
        cal["a"+k] = cal["right_"+k]/cal.issued
    add("逐月","同一批 W。分开统计主窗和近期，月初以 UTC 为准。",cal,
        "window/分期/l clock/纽约时钟 month/年月 issued/已发/i longs/多/i shorts/空/i "
        "right_180/快终点对/i a180/快准确率/p right_360/慢终点对/i a360/慢准确率/p "
        "first_correct_180/快首段对/i first_correct_360/慢首段对/i both_right/两档终点对/i "
        "joint_possible/均可提前同向/i both_lead/两档提前对/i")
    delta = pd.read_csv(root/"comparison.csv")
    add("相对基线","绝对水平为比例，其他为候选减基线的比例差。95% 区间来自 20,000 次按整月配对重抽。",delta,
        "window/分期/l lag/从T起秒数/i metric/指标/l source/候选/l reference/参照/l "
        "slots/日历数/i common/共同发出/i gain_on_common/共同时点值/p estimate/全组值/p low/下界/p high/上界/p")
    add("改判得失","只对比同日同时刻。增加和减少均相对参照方法，正值代表 W 多判对。",data("substitutions.csv"),
        "window/分期/l clock/纽约时钟 lag/从T起秒数/i reference/参照/l metric/指标/l n/日期/i "
        "different/方向有变/i gain/改对/i loss/改错/i other/其他/i net/净增/i retained/共同对/i")
    add("时点上限","允许事后知道答案并任意改向或放弃。仅为宽松的理论上限，不能据此选择交易。",
        pd.read_csv(root/"limits.csv"),"window/分期/l clock/纽约时钟 target/指标/l slots/时点/i "
        "same/同向真值/i opposed/反向真值/i fast_only/仅快可对/i slow_only/仅慢可对/i neither/都不可对/i "
        "upper/最多保留/i monthly_upper/月均上限/f required/所需数量/i")
    add("同时达标","仅作事后约束诊断。空白代表不可行。改向下限只统计保留的方向。两档始终用同一名单。",
        pd.read_csv(root/"joint.csv"),"window/分期/l clock/纽约时钟 goal/要求/l slots/时点/i "
        "side_min/每侧至少/i need/目标条数/i fixed_max/仅删最多/i free_max/可改向最多/i min_changes/改向下限/i")
    add("先检查日历","可用数据分钟宽松估计。各档和同向最低数是必要条件。逐笔上限允许事后改向或删选。",
        pd.read_csv(root/"capacity/summary.csv"),"window/分期/l clock/纽约时钟 target/指标/l "
        "slots/时点数/i required/目标/i min_each/各档最低数/i min_both/同向最低数/i "
        "available_fast/快档可能/i available_slow/慢档可能/i same/两档可同向/i "
        "minute_cap/分钟上限/i flagged/资料标记/i flag_cap/宽松上限/i raw_cap/逐笔上限/i "
        "raw_per_month/逐笔月均上限/f")
    old = pd.read_csv(root/"history/results/summary.csv")
    old["period"] = old.period.replace({"all":"2020.01 至 2021.11","2021":"2021 年 1–11 月"})
    add("早期反向复核","用更早的资料单独复核原有基线，涵盖 500 个工作日。没有并入 W。价格变化单位为基点。",
        old,"period/时期/l clock/纽约时钟 method/方法/l lag/从T起秒数/i group/分组/l sent/已发/i "
        "end_ok/终点对/i end_ok_per_sent/终点率/p first_ok/先走对/i opposite/先走反/i "
        "unresolved/未定/i first_ok_per_sent/首段占全部/p conditional/条件正确率/p "
        "lead_ok/提前对/i available/提前机会/i missed/时点内漏报/i "
        "gross_bp/毛均值/f net_bp/净均值7/f stress_bp/净均值15/f")
    add("早期对照","基线本身和同日对照的命中差。95% 区间按早期 23 个月单独重抽 20,000 次。",
        pd.read_csv(root/"history/results/comparison.csv"),
        "lag/从T起秒数/i metric/指标/l reference/参照/l days/日历数/i estimate/全组值/p low/下界/p high/上界/p")
    coverage = pd.read_csv(root/"coverage/coverage.csv")
    add("行情漏报","边界 0 或 59 表示首触分钟起点或末秒。总漏报包含错向及未及时发出。",coverage,
        base.replace("group/分组/l ","group/行情方向/l ")+"edge/边界秒/i total/行情数/i possible/可能覆盖/i "
        "outside/时段外/i silent/时段内沉默/i aligned/同向/i opposite/判反/i missed/总漏报/i recall/召回率/p")
    costs = pd.concat([summary.assign(mode="first"),data("cost-check.csv").assign(mode="aggressive")],
                      ignore_index=True)
    costs["delay"] = costs.lag-60
    add("成本及延迟","单位为基点。历史资金费有符号，净值按入口和末端名义分别扣除 7 或 15 基点。",
        costs[~costs.group.eq("clean")],base+"delay/判断后秒数/i mode/取价/l sent/已发/i "
        "priced/有价/i missing/缺价/i flag/资料标记/i funded/跨结算/i gross_bp/毛均值/f funding_bp/资金费均值/f "
        "net_bp/净均值7/f stress_bp/净均值15/f positive/净正7/i stress_positive/净正15/i")
    add("迟到重算","判断后第 330 秒比较，W 与 R 取价相同。不重置和重置的提前条件分列。",data("changes.csv"),
        "window/分期/l clock/纽约时钟 n/日期/i changed/变向/i fixed/改对/i broke/改错/i other/其他/i "
        "W_right/W终点对/i R_right/R终点对/i W_first_correct/W首段对/i R_first_correct/R首段对/i "
        "W_lead/W提前/i R_lead/R原锚提前/i R_reset_lead/R新锚提前/i latest_only_misses/只看最新漏掉/i")
    detail = data("late.csv.gz")
    detail["when"] = stamp(detail.t+390000)
    for name in ["W","R"]:
        detail[name+"_side"] = detail[name+"_d"].map(SIGN)
    add("迟到逐条","假设晚到一秒错过整点检查并补读。按当时同一首笔比较。1 表示满足，0 表示不满足。",
        detail,"window/分期/l clock/纽约时钟 when/预计到达北京时间/t W_side/原方向 R_side/重算后 "
        "changed/变向/i fixed/改对/i broke/改错/i W_net_bp/W净基点/f R_net_bp/R净基点/f t/UTC毫秒/u")
    ranking = pd.read_csv(root/"discrimination/auc.csv")
    add("机会与方向","AUC 衡量排序，0.5 为随机水平。方向只在两档均可提前且首触同侧的事后子集核算。",
        ranking,"window/分期/l clock/纽约时钟 method/方法/l question/任务/l n/分母/i positive/正例/i "
        "auc/排序AUC/f low/下界/f high/上界/f unusable_draws/无效重抽/i brier/Brier分数/f "
        "training_constant/训练常数/f difference/分数差/f")
    mechanism = pd.read_csv(root/"mechanism/effects.csv")
    add("整点前后","只作同日时段诊断。方向正确为 0 至 1 的比例，其他单位按指标。",mechanism,
        "window/分期/l metric/指标/l comparison/位置/l n/完整天数/i estimate/估计/f low/下界/f high/上界/f")
    raw = data("ledger.csv.gz")
    raw = raw[(raw.method=="W")&raw.lag.isin([180,360])].sort_values(["clock","t","lag"],ascending=[False,True,True]).copy()
    raw["at"] = stamp(raw.t+60000)
    raw["receipt"] = stamp(raw.t+1000*raw.lag)
    raw["local"] = stamp(raw.entry_ms).where(raw.entry>0,"缺")
    raw["direction"] = raw.d.map(SIGN)
    raw["entrance"] = (raw.entry/100).where(raw.entry>0)
    raw["last"] = (raw.end/100).where(raw.end>0)
    raw["outcome"] = np.select([raw.no_entry,raw.tie,raw.no_touch,raw.first_correct],
                              ["缺入口","同秒双触","未触","先走对"],default="先走反")
    raw["hit"] = raw.hit_sec.where(raw.hit_sec>=0)
    add("逐条核对","W 的两档并排相邻。前三个时间均为北京时间。价格单位 USDT，1 为满足，0 为未满足。",raw,
        "window/分期/l clock/纽约时钟 at/作出判断/t receipt/预计到达/t local/入口首笔/t direction/方向 "
        "entrance/入口价格/m last/半小时价格/m right/终点对/i outcome/首段结果 hit/触线距到达秒/i "
        "pre_move/送达前先动/i lead/提前且对/i gross_bp/毛基点/f net_bp/费后7/f stress_bp/费后15/f "
        "flag/资料标记/i gap_path/编号跳号/i t/UTC毫秒/u lag/从T起秒数/i")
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
    book.set_properties({"title":"RG21 BTCUSDT 日历时点与送达复核","author":"BTC Research",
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
    widths = dict(i=14,u=21,p=17,f=19,m=18,l=33,t=32,s=19,n=29,w=78)
    for number,(name,desc,cols,types,rows) in enumerate(tabs):
        sheet = book.add_worksheet(name)
        sheet.hide_gridlines(2)
        sheet.set_tab_color("#10756B" if number<4 else "#365877")
        sheet.set_zoom(90)
        sheet.merge_range(0,0,0,len(cols)-1,desc,title)
        sheet.set_row(0,32)
        sheet.set_row(1,26)
        sheet.set_default_row(21)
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
