"""Readable Chinese appendix. Export from fixed CSVs, then read every fixed value back."""
from datetime import datetime
from math import isclose
from pathlib import Path
import json
import sys

import openpyxl
import pandas as pd
import xlsxwriter
from ..base import check,dump

NAVY,SEA,PALE,BLUE,RED = "#112B43","#00716B","#E7F3F0","#265CA3","#9D4337"
ROOT = Path(__file__).resolve().parent
WINDOW = {"primary":"主窗","recent":"近期"}
SIDE = {"all":"全部","long":"多","short":"空","up":"向上","down":"向下"}
METRIC = {"right_180":"半小时 · 快","right_360":"半小时 · 慢","both_lead":"双档提前首触"}
TARGET = {"terminal":"半小时","initial":"首触","advance":"提前首触"}
METHOD = {"S":"S 首触模型","O":"O 终点模型","F":"F 逆 15 分钟","SO":"S 时点用 O","OS":"O 时点用 S",
          "long":"固定多","short":"固定空","last":"跟随 1 分钟","fade1":"逆 1 分钟",
          "move15":"跟随 15 分钟","fade15":"逆 15 分钟","flow5":"跟随净量","counter5":"逆净量"}
FORMAT = {"i":"#,##0","t":"General","p":"0.00%","b":"0.00;[Red](0.00);0.00",
          "u":"#,##0.00","d":"+0.00%;[Red](0.00%);0.00%","a":"0.00"}
ACTIVE = list("SOF")


class Book:
    def __init__(self,dest):
        self.dest = dest
        check(not dest.exists(),"new workbook required")
        self.wb = xlsxwriter.Workbook(dest,{"strings_to_formulas":False,"strings_to_urls":False})
        self.wb.set_properties(dict(title="收到预警后，哪边先走 | BTCUSDT",author="BTC Research",
                                   created=datetime(2026,12,28)))
        self.data = {}
        def fmt(**kw):
            return self.wb.add_format({"font_name":"Microsoft YaHei","font_size":10,"valign":"vcenter",**kw})
        self.title = fmt(bg_color=NAVY,font_size=15,bold=True,font_color="white",indent=1)
        self.note = fmt(bg_color=PALE,font_color=NAVY,text_wrap=True,indent=1)
        self.col = fmt(bg_color=SEA,font_color="white",bold=True,text_wrap=True,align="center")
        self.formats = {(name,i):fmt(bg_color=shade,indent=1,font_color=BLUE if name in ["p","d"] else NAVY,
                           num_format=code,align="left" if name=="t" else "right")
                        for name,code in FORMAT.items() for i,shade in enumerate(["#FFFFFF","#F1F5F9"])}

    def sheet(self,name,title,hint,spec,rows,pin=2):
        cols = [x.split("/") for x in spec.split()]
        page = self.wb.add_worksheet(name)
        page.hide_gridlines(2)
        page.set_zoom(85)
        page.set_tab_color([SEA,BLUE,NAVY][len(self.data)%3])
        page.set_landscape()
        page.fit_to_pages(1,0)
        page.repeat_rows(0,2)
        page.set_footer("&LBTCUSDT  ·  RG20D  |  历史模拟&R&P / &N")
        page.freeze_panes(3,pin)
        page.set_row(0,34)
        page.set_row(1,49)
        page.set_row(2,33)
        page.merge_range(0,0,0,len(cols)-1,title,self.title)
        page.merge_range(1,0,1,len(cols)-1,hint,self.note)
        saved = [[title],[hint],[x[0] for x in cols]]
        for j,(label,width,_) in enumerate(cols):
            page.set_column(j,j,int(width))
            page.write_string(2,j,label,self.col)
        for i,line in enumerate(rows,3):
            page.set_row(i,22)
            saved.append([])
            for j,(item,(_,width,style)) in enumerate(zip(line,cols,strict=True)):
                value = None if pd.isna(item) else str(item) if style=="t" else float(item)
                saved[-1].append(value)
                page.write(i,j,value,self.formats[style,(i-3)%2])
        check(len(saved)>3,name)
        self.data[name] = saved
        page.autofilter(2,0,len(saved)-1,len(cols)-1)

    def verify(self,path):
        self.wb.close()
        chk = openpyxl.load_workbook(self.dest,read_only=False,data_only=False,keep_links=False)
        check(chk.sheetnames==list(self.data),"sheets")
        checked = 0
        for s in chk:
            sample = self.data[s.title]
            check(s.auto_filter.ref and s.freeze_panes and s.max_row==len(sample)
                  and s.max_column==len(sample[2]),s.title)
            for row,wanted in zip(s.iter_rows(),sample,strict=True):
                for cell,value in zip(row,wanted+[None]*(len(row)-len(wanted)),strict=True):
                    got = cell.value
                    if isinstance(value,float):
                        ok = isinstance(got,(float,int)) and isclose(got,value,abs_tol=1e-10,rel_tol=1e-12)
                    else:
                        ok = got==value
                    check(ok and cell.data_type not in ("f","e"),(s.title,cell.coordinate,value,got))
                    checked += value is not None
        chk.close()
        dump(dict(checked_cells=checked,tabs={k:len(t)-3 for k,t in self.data.items()},
                  discrepancies=0,mode="values only"),path)


def build(dest,report):
    book = Book(dest)
    def load(name):
        return pd.read_csv(ROOT/name)
    def split(frame):
        q = frame[frame.method.isin(ACTIVE)].copy()
        q["seq"] = q.method.map({"S":0,"O":1,"F":2})
        return q.sort_values(["window","seq"],kind="stable")
    def portion(a,b):
        return a/b if b else None
    def main(row):
        return WINDOW[row.window],METHOD[row.method]
    fm = split(load("results/frequency.csv"))
    z = load("results/summary.csv")
    p = z[z["mode"].eq("first") & z.lag.isin([180,360])]
    g = p[p.group=="all"].set_index(["window","method","lag"])
    def fixed(r):
        return [g.loc[(r.window,r.method,k)] for k in [180,360]]
    def base(r):
        a,b = fixed(r)
        return [*main(r),r.n,r.per_month,a.first_per_signal,b.first_per_signal,a.accuracy,b.accuracy,
                r.both_lead/r.n,r.both_early/r.n,r.at_least_20,r.both_70_and_20]
    book.sheet("先看这里","01   收到预警后，哪边先走？    /    BTCUSDT 永续    ·    RG20D",
       "主窗为 2023.12 至 2026.05，近期为 2026.06 至 11。快、慢分别在计算后 2、5 分钟收到，检查起始后 30 分钟。首触指先走到预测方向 0.20%。无触、平价与缺价均不计对。末列仅检验单月总量与两档总体终点。",
       "时期/10/t 判断方法/20/t 总数/11/i 月均/11/a 首触快/13/p 首触慢/13/p 半小时快/13/p 半小时慢/13/p 双档提前首触/15/p 双档严格提前/15/p 达20的月数/14/i 达20且均达70%的月数/18/i",
       (base(r) for r in fm.itertuples()))
    book.sheet("多空拆分","02   多空分开检验    /    到达首笔与半小时",
       "提前首触需在收到前还未越界，收到 5 至 30 分钟才首次向预测方向走出 0.20%。严格提前还要求半小时同向。明确首触对率只以已明确首触为分母，其余比例都以该行全部预警为分母。先反后对揭示终点掩盖的逆向风险。",
       "时期/10/t 方法/19/t 方向/10/t 送达/10/t 总数/10/i 先对/10/i 先反/10/i 未触/10/i 双触/10/i 缺入口/11/i 首触率/13/p 明确首触对率/16/p 提前首触/12/i 严格提前/12/i 终点对/11/i 终点正确率/15/p 先反后对/12/i 先对后反/12/i",
       ([*main(r),SIDE[r.group],"快" if r.lag==180 else "慢",r.n,r.first_correct,r.first_opposite,
         r.no_touch,r.tie,r.no_entry,r.first_per_signal,r.first_given_touch,r.lead,r.early,r.right,r.accuracy,
         r.right_after_opposite,r.first_then_wrong] for r in split(p).itertuples()),3)
    q = split(load("why/limits.csv"))
    book.sheet("未提前原因","03   多少条真的有机会提前？",
        "按从左至右的优先级，逐条只计一个原因。两档任一缺价、已动、太快、没有明确单侧，或两档方向冲突，都不能同时提前命中。机会中的命中率只可事后解释，不可用来筛选。",
        "时期/10/t 方法/19/t 方向/10/t 总数/10/i 缺入口/11/i 收到前已动/14/i 不足5分钟/14/i 未触或双触/14/i 两档冲突/13/i 机会/11/i 机会率/12/p 机会内对/13/i 机会内错/13/i 机会内对率/15/p 全体提前率/15/p",
        ([*main(r),SIDE[r.group],r.n,r.no_entry,r.already_moved,r.too_fast,r.ambiguous_or_no_touch,
          r.opposite_labels,r.opportunity,r.opportunity_rate,r.both_lead,r.wrong,r.conditional_rate,
          r.realized_rate] for r in q.itertuples()),3)
    mon = split(load("results/monthly.csv"))
    book.sheet("逐月","04   全部月份    /    UTC 自然月",
        "三组独立计数，互有重合，不相加。快慢各自半小时方向，百分比以当月该方法的全部提醒为分母。两档都对需要同一条提醒在两种送达时间均对。末两列为按可标价条目平均的每端 7 bp 模拟净值。",
        "月份/14/t 方法/19/t 总数/10/i 多/9/i 空/9/i 快对/10/i 慢对/10/i 快对率/12/p 慢对率/12/p 两档都对/13/i 双档提前首触/15/i 双档严格提前/15/i 快净bp/13/b 慢净bp/13/b",
        ([r.month,METHOD[r.method],r.n,r.longs,r.shorts,r.right_180,r.right_360,
          portion(r.right_180,r.n),portion(r.right_360,r.n),r.both_right,r.both_lead,r.both_early,
          portion(r.net_bp_180,r.priced_180),portion(r.net_bp_360,r.priced_360)] for r in mon.itertuples()))
    book.sheet("费用","05   送达延时与成本    /    1 bp = 0.01%",
        "延时从一分钟判断完成起算。两端各按名义金额 7 或 15 bp，计入实际资金费，费用栏为每条有价预警的平均值。按侧表示用同向主动成交及反向主动成交作敏感性对照。未接入账户，未观察用户实际成交。",
        "时期/10/t 方法/19/t 口径/12/t 延时秒/12/i 总数/10/i 有价/10/i 半小时对/12/i 对率/12/p 跨资金费/12/i 毛bp/12/b 资金费bp/14/b 净7bp/13/b 净15bp/13/b 净正7/11/i 净正15/11/i",
        ([*main(r),"首笔" if r.mode=="first" else "按侧",r.lag-60,r.n,r.priced,r.right,r.accuracy,
          r.funded,r.gross_bp,r.funding_bp,r.net_bp,r.stress_bp,r.positive,r.stress_positive]
         for r in split(z[z.group=="all"]).itertuples()),3)
    b = load("results/intervals.csv")
    def ref(r):
        return "、".join(METHOD[x] for x in r.rule.split("+"))
    book.sheet("基线差异","06   新模型相对四种基线    /    仅主窗",
        "差为 S 减对照，负数表示落后。差值以百分比显示，1% 对应 1 个百分点。配对自然月重抽 20,000 次，每次重选最强简单规则，对 12 项比较作区间校正。若区间跨零，不能认定稳定优势。",
        "指标/20/t 对照/25/t 选法/18/t 新模型/14/p 对照率/14/p 差/13/d 下界/13/d 上界/13/d 空分母/11/i",
        ([METRIC[r.metric],ref(r),"同刻最强" if r.reference=="best" else "预先指定",r.rate,
          r.control,r.diff,r.lower,r.upper,r.empty] for r in b.itertuples()))
    y = split(load("waves/counts.csv"))
    book.sheet("波段漏报","07   反向与漏报    /    分母独立于提醒",
        "波段定义独立于提醒。波段开始前 5 至 30 分钟收到同向提醒才算覆盖。边界为首触所在分钟的第 0 或 59 秒。未同向含反向和无预警。不同边界和时间档重复使用相同波段，不可相加。",
        "时期/10/t 方法/19/t 波段/10/t 送达/10/t 边界秒/11/i 总波段/12/i 同向/11/i 反向/11/i 无预警/12/i 未同向/12/i 覆盖率/13/p 无候选/12/i 被冷却/12/i 未过排名/12/i",
        ([*main(r),SIDE[r.group],"快" if r.lag==180 else "慢",r.edge,r.total,r.aligned,r.opposite,
           r.absent,r.missed,r.recall,r.no_candidate,r.cooldown,r.below_filter] for r in y.itertuples()),3)
    lim = split(load("limits/frontier.csv"))
    checks = json.loads((ROOT/"limit-check.json").read_text())
    lookup = {(r["window"],r["method"],r["target"]):r for r in checks["checks"] if r["task"]=="repair"}
    def bound(r):
        row = lookup[r.window,r.method,r.target]
        status = "已核实" if row["proved"] else "仅区间"
        if row["bound"] is None and row["proved"]:
            status = "改向也不足"
        return [*main(r),TARGET[r.target],r.n,r.floor,r.side_min,r.overall,r.split,
                portion(r.split,r.months),row["bound"],row["witness"],status]
    book.sheet("删减极限","08   事后已知全程价格时，最多能留多少？    /    仅作可行性诊断",
       "两档分别达到 70%。仅删减列分总体及多空各达标，下界与证据列给出要达到月均 20 条时至少需改的方向数。空白表示无满足条件的计数或未证明。只提供计数，不给任何按未来结果挑选的名单。",
       "时期/10/t 方法/19/t 目标/14/t 总数/10/i 数量要求/12/i 每侧最低/12/i 总体最多/13/i 分侧最多/13/i 分侧月均上限/16/a 改向下界/13/i 改向证据/13/i 结论/17/t",
       (bound(r) for r in lim.itertuples()))
    labels = {"right":"终点对","first":"首触对","lead":"提前首触","early":"严格提前",
              "positive":"费用7后正","stress_positive":"费用15后正","right_after_opposite":"先反后对"}
    grid = split(load("delivery/stable.csv"))
    book.sheet("送达稳定性","09   收到时间逐秒变动    /    算完后第 120 至 300 秒",
       "181 个时间情形作用在同一组预警上。端点同时满足与中间有失效的差等于全程满足。最低和最高只看某一秒符合的总条数。不能把 181 个情形当独立样本。",
       "时期/10/t 方法/19/t 方向/10/t 检查项/17/t 总数/10/i 端点都满足/15/i 中间失效/13/i 全程满足/13/i 全程占比/13/p 从未满足/13/i 单秒最低/13/i 单秒最高/13/i",
       ([*main(r),SIDE[r.group],labels[r.metric],r.n,r.endpoints,r.unstable,r.stable,portion(r.stable,r.n),
          r.never,r.minimum,r.maximum] for r in grid.itertuples()),3)
    alerts = load("results/ledger.csv.gz")
    primary = alerts[(alerts.method=="S")&alerts.lag.isin([180,360])].sort_values(["t","lag"])
    def event(r):
        side = "多" if r.d==1 else "空"
        start = pd.Timestamp(r.t,unit="ms",tz="UTC")
        due = start+pd.Timedelta(seconds=r.lag)
        stamp = lambda u:u.strftime("%Y-%m-%d %H:%M")
        status = ("缺入口" if r.no_entry else "同秒双触" if r.tie else "未触线" if r.no_touch
                  else "先对" if r.first_correct else "先反")
        direction = "缺报价" if r.missing else "平" if r.flat else "对" if r.right else "反"
        return [stamp(start+pd.Timedelta(seconds=60)),stamp(due.tz_convert("Asia/Shanghai")),side,
                "快" if r.lag==180 else "慢",WINDOW[r.window],r.entry/100 if r.entry else None,
                r.end/100 if r.end else None,status,r.hit_sec if r.hit_sec>=0 else None,direction,
                int(r.pre_move),int(r.lead),int(r.early),r.net_bp,r.stress_bp]
    check(len(primary)==2*len(primary.t.unique())==2*fm[fm.method=="S"].n.sum(),"S rows")
    book.sheet("逐次核查","10   新模型 S 的完整记录    /    每条预警快慢各一行",
        "第一列是算完时刻 UTC，第二列是模拟收到时刻，已转为北京时间。价格为 USDT，净值为基点。收到前已动、提前首触和严格提前用 1 表示成立。空白表示无可用价格、没有首触或无法标价。",
        "算完时刻UTC/23/t 收到时间北京/23/t 方向/10/t 档位/10/t 时期/10/t 收到首笔/16/u 半小时后/16/u 首触/13/t 首触秒/11/i 终点/11/t 收到前已动/14/i 提前首触/13/i 严格提前/13/i 净7bp/13/b 净15bp/13/b",
        (event(r) for r in primary.itertuples()),3)
    c = ROOT.parent/"selector"
    combined = pd.read_csv(c/"results/summary.csv")
    l = combined[(combined.clock=="L") & combined["mode"].eq("first") & combined.lag.isin([180,360])
                 & combined.method.isin(["MM","FF"])]
    book.sheet("旧时钟复核","11   RG20C    /    相隔 1 至 5 分钟的旧方法",
        "此页主窗比前面短，为 2024.12 至 2026.05 的 18 个月。L 先盘整再出现成交笔数翻倍。MM 为旧模型自行选时和判向，FF 只使用逆 15 分钟涨跌，各自执行同一排名和冷却。不能把两组样本相加。",
        "时期/10/t 方法/19/t 方向/10/t 送达/10/t 总数/10/i 首触对/11/i 首触反/11/i 首触率/13/p 半小时对/12/i 半小时率/13/p 严格提前/13/i 净7bp/13/b 净15bp/13/b",
        ([WINDOW[r.window],"MM 模型" if r.method=="MM" else "FF 逆 15 分钟",SIDE[r.group],
          "快" if r.lag==180 else "慢",r.n,r.first_correct,r.first_opposite,r.first_correct/r.n,r.right,
          r.accuracy,r.early,r.net_bp,r.stress_bp] for r in l.itertuples()),3)
    policy = {"batch":"全部补读","clean":"拦截已动","latest":"只读最新"}
    pub = {"instant":"每分钟","ready":"边界可读","late":"晚一秒"}
    units = split(load("polling/counts/summary.csv"))
    book.sheet("每五分钟","12   每五分钟读取    /    跨过的分钟不能丢",
        "主相位为每小时 00、05 等分钟整，另列平移 1 至 4 分钟。边界可读与晚一秒各留 30 秒送达。拦截已动只看检查时可见的完整分钟。按原数评估漏传，按已送达数量看误报。各假设互相重叠。",
        "时期/10/t 方法/19/t 发布时间/15/t 相位/10/i 读取规则/15/t 原数/10/i 送达/10/i 未送达/11/i 月均/10/a 终点对/11/i 占送达/13/p 占原数/12/p 首触对/11/i 提前首触/13/i 严格提前/13/i 净7bp/12/b 净15bp/12/b",
        ([*main(r),pub[r.scenario],r.phase if r.phase>=0 else None,policy[r.policy],r.source,r.sent,
          r.suppressed,r.monthly,r.right,r.per_received,r.per_original,r.first,r.lead,r.early,r.net_bp,
          r.stress_bp] for r in units[units.group=="all"].itertuples()),3)
    logged = split(load("polling/recovered/summary.csv"))
    book.sheet("补读重试","13   固定等一秒再检查    /    仅本地重放",
       "仅假设分钟发布晚一秒。每五分钟边界加一秒检查，保留全部分钟，再给 30 秒送达。中断恢复只检验临时数据库内记录的完整性。与现实收件及成交之间存在差别。不能据此从历史选择推送时间。",
       "时期/10/t 方法/19/t 方向/10/t 总数/10/i 终点对/11/i 终点对率/13/p 首触对/11/i 首触反/11/i 未触线/11/i 缺入口/11/i 提前首触/12/i 严格提前/12/i 净7bp/13/b 净15bp/13/b",
       ([*main(r),SIDE[r.group],r.n,r.right,r.accuracy,r.first,r.first_wrong,r.no_touch,r.no_entry,r.lead,
          r.early,r.net_bp,r.stress_bp] for r in logged.itertuples()),3)

    book.verify(report)


if __name__=="__main__":
    build(*map(Path,sys.argv[1:]))
