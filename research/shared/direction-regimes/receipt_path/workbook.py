"""Formula-free Chinese review tables. Re-read each emitted data cell and all sheet headers."""
from datetime import datetime
import json
import math
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np
import openpyxl
import pandas as pd
import xlsxwriter

from .schedule import HERE, check


NAMES = dict(window="样本", month="决策月", calendar="发信办法", minutes="延迟分钟", side="预测侧",
             rule="方法", group="行情侧", n="原条数", issued="保留", right="判对", accuracy="准确率",
             per_slot="占原条数", cancelled="取消", cancelled_right="取消中判对", pre_hit="提前触线",
             early_hit="严格提前", early_rate="严格提前率", cancelled_early="被取消的提前命中",
             priced="有价格", unpriced="缺价格", flat="平价", funded="跨资金费", gross="毛基点",
             funding="资金费基点", net7="净基点 7", net15="净基点 15", edge="触线秒", total="行情总数",
             aligned="同向覆盖", opposite="报反", absent="无提醒", missed="漏报", lost="取消丢失",
             avoided="取消免报反", recall="覆盖率", first_correct="两分钟对", last_correct="五分钟对",
             both="两端均对", neither="两端均错", always="全程均对", never="全程未对", caught_late="中途失手",
             missed_mid="中途转对", seconds_missed_failure="整秒漏掉失手", seconds_missed_success="整秒漏掉判对",
             cause_entry="仅首价足以", cause_end="仅终价足以", cause_both="两者各自足以", cause_neither="需同时变",
             cause_unpriced="未定价", same_direction="涨跌始终不变", policy="策略", n_min="最少保留", n_max="最多保留",
             worst="最低准确率", best="最高准确率", weighted="均匀延迟准确率", worst_ms="最低时毫秒",
             best_ms="最高时毫秒", pass_ms="达标毫秒数", mean_issued="平均发出", mean_right="平均判对",
             baseline="最强参照", control="对照准确率", gap="差值", lo="区间下限", hi="区间上限", empty="无效抽样",
             d="决策 UTC", Wait="等下一条", Swap="突变先发", arm="来源", X="原判断", B="纯量价", anchor="参考价",
             fast="两分钟保留", slow="五分钟保留", seconds="整秒", expires="过期毫秒", first_failure="首失手毫秒",
             cause="首次失手解释", right_ms="正确毫秒数", right_seconds="正确整秒数", flat_ms="平价毫秒数",
             unpriced_ms="缺价毫秒数", issued_ms="保留毫秒数", kept_right_ms="保留正确毫秒",
             guard="不追价保留", received="模拟收到 UTC", entry_ms="首笔 UTC", entry="首价", end_ms="终笔 UTC",
             end="终价", actual="实际涨跌", pre_sec="送达前触线秒", hit_sec="收到后触线秒", first_side="首触方向",
             early="严格提前方向", x_ok="原判对", x7="原净基点 7", x15="原净基点 15",
             scenario="统一时点", ms="延迟毫秒", slots="原数量", hits="原命中", best_rate_with_600="保留六百上限",
             new_correct_needed="至少缺几条", max_at_70="总体最多留", max_with_sides="分侧最多留",
             delays="延迟集合", menu="允许改向", stable_long="可全对多", stable_short="可全对空",
             base_correct="原全对", possible="可达全对", ceiling="六百条上限", deficit="仍缺几条",
             min_changes_overall="总体最少改向", sides_feasible="分侧可行", min_changes_with_sides="分侧最少改向")
RATES = set("上限比例 accuracy per_slot early_rate recall best worst weighted control gap lo hi ceiling best_rate_with_600".split())
FLOAT = set("gross funding net7 net15 x7 x15 anchor entry end mean_issued mean_right".split())
CLOCK = set("d received entry_ms end_ms".split())
MAP = dict(primary="主窗", recent="近期", Swap="突变先发", Wait="等下一条", long="多", short="空", up="上涨",
           down="下跌", all="全部", X="原提醒", Guard="不追价", Reverse="反向触线取消", B="纯量价",
           Fade="逆一小时", Long="固定多", Short="固定空", B_kept="保留时点用量价", Fade_kept="保留时点用逆势",
           entry="仅首价足以", end="仅终价足以", both="两者各自足以", neither="两者共同", unpriced="缺价格",
           na="不适用", fast="两分钟", slow="五分钟", best="原正确最多", worst="原正确最少",
           most_with_sides="两侧最多留", ends="仅两端", seconds="全部整秒", ms="全部毫秒", XB="原或量价", free="任意一次")
NOTES = [
    ("样本", "主窗 2023 年 12 月至 2026 年 5 月，近期为随后 6 个月。均为反复研究的历史。没有真实送达、账户或下单。"),
    ("原提醒", "两次 P 中等第二条，或者中间遇首条 J 就先发。P 为既有日历，J 为窄幅内仓位突变。时点会重叠。X 加入仓位，B 只用量价。"),
    ("方向与费用", "多为 1，空为 −1。收到与半小时后各取计划时刻起十秒内首价，等价不计对。价格单位 USDT。每端各计 7 或 15 基点并扣资金费。"),
    ("取消规则", "在模拟接收前 15 秒停止观察。相对决策前收价顺向走出 0.1% 即取消，之后回撤也不恢复。保留为 1，取消为 0。过期 300001 表示窗内未过期。"),
    ("分母", "准确率按实际保留数。占原条数按原时点分母。取消中判对按同一条原本的预测计算。两个日历、两档延迟分别看。"),
    ("提前", "送达前未触及参考价上下 0.2%，收到后第 300 至 1799 秒才首次单向触及首价上下 0.2%，且半小时终点与预测同向。触线秒为 −1 表示未触线。"),
    ("覆盖", "按独立行情触线前 5 至 30 分钟是否收到同向判断统计，报反和无信号都算漏报。触线秒 0 与 59 分别按触线分钟首秒和末秒。"),
    ("延迟", "每条提醒的延迟从 120000 到 300000 毫秒，共 180001 种，整秒仅 181 种。最低、最高是统一时点的情景，不能当作新增样本。"),
    ("首次失手", "仅分析原判断两端都对、中间曾错的条目。固定最早终价只动首价，再固定最早首价只动终价。反事实只用于解释。−1 表示不适用。"),
    ("数学上限", "只删上限允许预知结果。固定名单另要求每一条都面对自己的最不利延迟，允许改向也只能改一次。空白为无解，严禁当作可实现表现。"),
    ("区间", "同一决策月同步抽样 20000 次。每次重选最强参照，四组各列双侧 98.75% 区间。近期只作描述。")
]


def prep(df, keys):
    x = df.loc[:, keys.split()].copy()
    for k in x:
        check(k in NAMES, k)
        if k in CLOCK:
            dates = pd.to_datetime(x[k].where(x[k] > 0), unit="ms", utc=True)
            x[k] = dates.dt.strftime("%Y-%m-%d %H:%M:%S.%f").str[:-3]
        elif k in ("anchor", "entry", "end"):
            x[k] = x[k].where(x[k] > 0)/100
        elif x[k].dtype == object:
            x[k] = x[k].map(lambda v: MAP.get(v, v))
    return x


def sheets():
    def table(name):
        return pd.read_csv(HERE/"results"/name)
    def detail(name):
        return pd.read_csv(HERE/"sweep"/name)
    yield "读表", "BTCUSDT 永续历史模拟  ·  时间统一为 UTC  ·  所有数值均可由研究分支重算", pd.DataFrame(NOTES, columns=["项目", "说明"])
    columns = "window calendar minutes rule side n issued right accuracy cancelled cancelled_right per_slot early_hit early_rate cancelled_early gross funding net7 net15 priced unpriced flat funded"
    summary = table("summary.csv")
    main = summary[summary.rule.isin(["Guard", "X"]) & summary.side.eq("all")]
    yield "方向对照", "原提醒与不追价成对比较。每个时间窗、日历和延迟分别计算。", prep(main, columns)
    yield "多空与对照", "最后两种方法只用于分离选时与判向。无方向样本的比率留空。", prep(summary, columns)
    intervals = table("intervals.csv").rename(columns={"best": "baseline"})
    yield "月度重抽", "差值为不追价减同日历最强参照。区间仅包括主窗。", prep(intervals, "calendar minutes accuracy baseline control gap lo hi empty")
    yield "延迟稳定性", "原方向的 180001 个时刻逐一判定。中途失手仅含两端都对的提醒。", prep(
        detail("stability.csv"), "window calendar side n first_correct last_correct both always caught_late neither never missed_mid seconds_missed_failure seconds_missed_success cause_entry cause_end cause_both cause_neither cause_unpriced same_direction")
    yield "统一延迟", "所有消息使用同一延迟。达标毫秒数只检查主窗总体及两侧的频率和准确率条件。", prep(
        detail("delays.csv"), "window calendar policy side n_min n_max worst best weighted worst_ms best_ms mean_issued mean_right pass_ms")
    yield "独立行情", "分上涨和下跌核对。取消丢失为原先可同向覆盖、取消后未覆盖的段数。", prep(
        table("waves.csv"), "window calendar minutes edge rule group total aligned opposite absent missed recall lost avoided")
    yield "分月", "按决策 UTC 月分开，保留空月份，零分母的比率留空。", prep(table("months.csv.gz"), "month "+columns)
    yield "只删上限", "统一时点收信。允许事后删除任意消息而不变更判断。", prep(
        pd.read_csv(HERE/"limits/scenarios.csv"), "calendar scenario ms slots hits best_rate_with_600 new_correct_needed max_at_70 max_with_sides")
    yield "固定名单上限", "固定 600 条名单，独立最不利延迟。先知结果无法交易。", prep(
        pd.read_csv(HERE/"limits/fixed.csv"), "calendar delays menu n base_correct stable_long stable_short possible ceiling min_changes_overall deficit sides_feasible min_changes_with_sides")
    extra = pd.read_csv(HERE/"notes/individual.csv")
    extra = extra.rename(columns={"no_success": "从未判对", "always_opposite": "全程反向", "agree_wrong": "两模型同错",
                                  "best_if_individual_times": "最多判对", "required_70": "目标命中数",
                                  "still_short": "仍缺条数", "opposite_mid": "中途反向", "lost_mid": "中途失手",
                                  "median_bad_duration_ms": "失手毫秒中位数", "rate_upper": "上限比例"})
    other = extra[["从未判对", "全程反向", "两模型同错", "最多判对", "上限比例", "目标命中数", "仍缺条数", "中途失手", "中途反向", "失手毫秒中位数"]]
    yield "逐条择时上限", "保留原提醒总量，事后为每条单独挑选最有利的延迟。仅用于解释。", pd.concat([prep(extra, "window calendar side n"), other], axis=1)
    yield "逐条路径", "等下一条与突变先发列等于 1 时属于该日历。毫秒数按单条的全部延迟计。", prep(
        detail("paths.csv"), "d window arm Wait Swap X B anchor fast slow expires first_correct last_correct both always caught_late first_failure cause right_ms right_seconds flat_ms unpriced_ms issued_ms kept_right_ms")
    v = table("endpoints.csv.gz")
    v["x_ok"] = v.X.eq(v.actual).astype(int)
    for rate in (7, 15):
        v["x"+str(rate)] = v.X*(v.move-v.fee)-rate*v.turnover
    yield "逐条接收", "每个时刻各有两档。即使被取消也保留原方向的费用与结果。", prep(
        v.sort_values(["d", "minutes"]), "d minutes arm Wait Swap X guard received entry_ms entry end_ms end actual x_ok x7 x15 pre_sec hit_sec first_side early")


def values(df):
    for row in df.itertuples(index=False, name=None):
        yield [None if pd.isna(x) else x.item() if isinstance(x, np.generic) else x for x in row]


def generate(path):
    data = list(sheets())
    check(not path.exists(), "new workbook only")
    with xlsxwriter.Workbook(path, {"strings_to_formulas": False, "strings_to_urls": False}) as work:
        work.set_properties({"title": "BTC 永续 · 送达与方向", "created": datetime(2026, 12, 29)})
        def fmt(ink, paper, **kwargs):
            return work.add_format({"font_name": "Microsoft YaHei", "font_color": ink, "bg_color": paper,
                                    "valign": "vcenter", "font_size": 11, **kwargs})
        title = fmt("#FFFFFF", "#142E38", font_size=14, bold=True, indent=1)
        note = fmt("#145950", "#D9EEE9", text_wrap=True, indent=1)
        head = fmt("#FFFFFF", "#106560", bold=True, align="center")
        types = {"rate": "0.00%", "price": "#,##0.00", "bp": "0.0000", "general": "General"}
        styles = {(i, flag): fmt("#142E38", color, num_format=pattern, align="center")
                  for i, color in enumerate(("#FFFFFF", "#F0F6F5")) for flag, pattern in types.items()}
        wrap = fmt("#132D37", "#F0F6F5", text_wrap=True, indent=1)
        for i, (name, why, df) in enumerate(data):
            ws = work.add_worksheet(name)
            ws.hide_gridlines(2)
            ws.set_tab_color("#086759" if i < 4 else "#9D5433" if i in (8, 9) else "#366D85")
            ws.freeze_panes(3, min(2, len(df.columns)-1))
            ws.set_zoom(90)
            ws.set_row(0, 33)
            ws.set_row(1, 34)
            ws.set_row(2, 25)
            ws.merge_range(0, 0, 0, len(df.columns)-1, f"{i+1:02d}    {name}     /     收到后 30 分钟方向核查", title)
            ws.merge_range(1, 0, 1, len(df.columns)-1, why, note)
            kinds = []
            for j, k in enumerate(df):
                label = NAMES.get(k, k)
                width = max(15, 2*len(label)+4, 29 if k in CLOCK else 0, 20 if k in ("rule", "baseline", "cause", "scenario") else 0)
                ws.set_column(j, j, 95 if k == "说明" else width)
                ws.write(2, j, label, head)
                kinds.append("rate" if k in RATES else "price" if k in ("entry", "anchor", "end")
                             else "bp" if k in FLOAT else "general")
            ws.autofilter(2, 0, 2+len(df), len(df.columns)-1)
            for ix, row in enumerate(values(df), start=3):
                ws.set_row(ix, 53 if i == 0 else 20)
                for j, value in enumerate(row):
                    style = wrap if i == 0 and j == 1 else styles[ix % 2, kinds[j]]
                    check(ws.write(ix, j, value, style) == 0, ("write", name, ix, j))
    with ZipFile(path) as z:
        check(z.testzip() is None and not any("externalLinks" in k for k in z.namelist()), "xlsx package")
    book = openpyxl.load_workbook(path, read_only=True, data_only=False)
    check(book.sheetnames == [sheet[0] for sheet in data], "sheet sequence")
    receipt = dict(sheets={}, cells=0)
    for name, note, df in data:
        page = book[name]
        check(page.max_row == len(df)+3 and page.max_column == len(df.columns), name)
        rows = page.iter_rows(min_row=3)
        check([c.value for c in next(rows)] == [NAMES.get(k, k) for k in df], "labels")
        for ix, (actual, expected) in enumerate(zip(rows, values(df), strict=True)):
            for k, (cell, target) in enumerate(zip(actual, expected, strict=True)):
                good = cell.value == target
                if isinstance(target, float) and isinstance(cell.value, (float, int)):
                    good = math.isclose(target, cell.value, abs_tol=1e-10, rel_tol=1e-13)
                check(good and cell.data_type != "f", (name, ix, k))
                receipt["cells"] += 1
        receipt["sheets"][name] = len(df)
    book.close()
    return receipt


if __name__ == "__main__":
    dest = Path(sys.argv[1])
    dest.mkdir()
    record = generate(dest/"btc-receipt.xlsx")
    (dest/"workbook.json").write_text(json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2)+"\n")
    print(record)
