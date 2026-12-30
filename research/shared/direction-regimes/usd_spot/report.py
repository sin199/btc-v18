"""Build static, filterable Chinese evidence sheets from published CSVs. No market access."""
from datetime import datetime, timezone
from pathlib import Path
import sys

import pandas as pd
import xlsxwriter

HERE = Path(__file__).resolve().parent
WINDOW = {"primary": "主窗", "recent": "近期"}
SIDE = {"all": "全部", "long": "看多", "short": "看空"}
CAL = {"Swap": "先发", "Wait": "等待", "Pulse": "冲量"}
SIGN = {-1: "空", 0: "无", 1: "多"}
SOURCE = {"Swap": "USD", "Wait": "USD", "Pulse": "Lead"}
STATE = {"unverified": "资料存疑", "prior_hit": "送达前已触线", "fast_hit": "不足 5 分钟",
         "no_hit": "窗口内未触线", "late_one": "第 5–29 分钟单触", "two_sided": "同分钟双触"}
NAVY, TEAL, RED, INK, SOFT = "#142D45", "#006D6B", "#AB422D", "#173953", "#F0F5F7"


def pair(name):
    a = pd.read_csv(HERE/"results"/name)
    b = pd.read_csv(HERE/"pulse/results"/name).assign(calendar="Pulse")
    if name == "waves.csv":
        b = b.rename(columns={"covered": "hits", "group": "wave", "edge": "offset"})
    return pd.concat([a, b], ignore_index=True)


def collect():
    summary = pair("summary.csv")
    months = pair("months.csv.gz")
    focus = months[months.rule.eq(months.calendar.map(SOURCE))].copy()
    overall = summary[summary.side == "all"]
    data = {}
    for w in WINDOW:
        for cal, rule in SOURCE.items():
            sub = summary[(summary.window == w) & (summary.calendar == cal)]
            for lag in sorted(sub.minutes.unique()):
                frame = sub[sub.minutes == lag]
                r = frame[frame.rule == rule].set_index("side")
                m = focus[(focus.window == w) & (focus.minutes == lag) &
                          (focus.calendar == cal) & (focus.side == "all")]
                x = overall[(overall.window == w) & (overall.calendar == cal) &
                            (overall.minutes == lag) & (overall.rule == "X")].iloc[0]
                row = r.loc["all"].to_dict()
                row.update(long=r.at["long", "accuracy"], short=r.at["short", "accuracy"],
                           per_month=m.n.mean(), months20=int((m.n >= 20).sum()),
                           total_months=len(m), base=x.accuracy)
                data[w, cal, int(lag)] = row
    timing = pd.read_csv(HERE/"pulse/timing/summary.csv").set_index(["window", "minutes", "group"])
    paired = pd.read_csv(HERE/"pulse/timing/paired.csv").set_index(["minutes", "metric"])
    return data, summary, focus, timing, paired


def utc(ms):
    return datetime.fromtimestamp(int(ms)/1000, timezone.utc).replace(tzinfo=None) if ms > 0 else None


def yes(x):
    return "是" if x else "否"


def ledger(pulse):
    path = ("pulse/" if pulse else "") + "results/ledger.csv.gz"
    frame = pd.read_csv(HERE/path)
    if pulse:
        frame = frame.assign(calendar="Pulse", gross=frame.move*frame.Lead,
                             funding=frame.fee*frame.Lead)
        for cost in (7, 15):
            frame["net"+str(cost)] = frame.gross-frame.funding-cost*frame.turns
    for r in frame.itertuples(index=False):
        sign = r.Lead if pulse else r.USD
        hit = sign != 0 and sign == r.actual
        diff = "相同" if r.X == sign else ("改对" if hit else ("改错" if r.X == r.actual else "都错"))
        extra = ([r.z/10000, r.history, r.ge, SIGN[r.USD]] if pulse else
                 [r.arm, yes(not r.source_0), SIGN[r.Raw]])
        yield [WINDOW[r.window], CAL[r.calendar], utc(r.d), r.minutes, SIGN[sign], SIGN[r.actual],
               yes(hit), SIGN[r.X], diff, SIGN[r.B], utc(r.received), utc(r.entry_ms), r.entry/100,
               utc(r.end_ms), r.end/100, r.gross, r.funding, r.net7, r.net15, utc(r.event), *extra]


def paths():
    table = pd.read_csv(HERE/"pulse/timing/paths.csv.gz")
    names = {"Lead": "冲量", "Control": "普通对照", "Original": "原先发 X"}
    for r in table.itertuples(index=False):
        control = r.rule == "Control"
        yield [WINDOW[r.window], names[r.rule], utc(r.d), r.minutes, STATE[r.state], yes(r.sustained),
               None if control else yes(r.correct), SIGN[r.side], utc(r.received),
               None if r.before < 0 else r.before, None if r.first < 0 else r.first, SIGN[r.polarity],
               yes(r.wave), utc(r.anchor), utc(r.touch), SIGN[r.direction],
               ("锚点前或同刻" if r.before_anchor else "锚点后") if r.wave else None,
               yes(r.aligned) if r.wave and not control else None, yes(r.paired), utc(r.treated) if r.paired else None]


def kpis(frame, monthly):
    for r in frame.itertuples(index=False):
        key = [r.month] if monthly else [r.rule]
        yield [WINDOW[r.window], CAL[r.calendar], *key, r.minutes, SIDE[r.side],
               r.n, r.issued, r.correct, r.accuracy, r.fixed, r.spoiled, r.priced, r.funded, r.gross,
               r.funding, r.net7, r.net15]


def coverage():
    for r in pair("waves.csv").itertuples(index=False):
        yield [WINDOW[r.window], CAL[r.calendar], r.rule, r.minutes, r.offset,
               {"all": "全部", "up": "上涨", "down": "下跌"}[r.wave], r.n,
               r.hits, r.opposite, r.absent, r.missed, r.recall]


def matches():
    reasons = {"no_time": "无可选时点", "caliper": "活跃度或波幅不符", "spacing": "间隔冲突", "paired": "配对"}
    for r in pd.read_csv(HERE/"pulse/matched.csv").itertuples(index=False):
        p = r.match != 0
        yield [WINDOW[r.window], utc(r.d), reasons[r.reason], utc(r.match), r.weeks if p else None,
               r.dt if p else None, r.nearby, r.caliper, r.permitted, r.range_bp, r.trades,
               r.control_bp if p else None, r.control_trades if p else None, r.distance if p else None]


NAMES = {"Original": "原先发 X", "USD": "先发加价差", "Lead": "冲量",
         "Matched": "冲量已匹配", "Control": "普通对照"}


def excursions():
    a = pd.read_csv(HERE/"pulse/precision/results/summary.csv")
    for r in a.itertuples(index=False):
        yield [WINDOW[r.window], NAMES[r.rule], r.minutes, SIDE[r.side], r.n, r.hit, r.none, r.first_ok,
               r.on_hit, r.on_all, r.final_ok, r.first_only, r.final_only, r.early, r.early_ok,
               r.sustained, r.sustained_ok, r.matched, r.before_anchor, r.same_wave, r.excluded]


def evidence():
    a = pd.read_csv(HERE/"pulse/precision/results/paths.csv.gz")
    usd = pd.read_csv(HERE/"lock/calls.csv").set_index("d").USD
    for r in a.itertuples(index=False):
        known = r.rule != "Control"
        yield [WINDOW[r.window], NAMES[r.rule], utc(r.d), r.lag, SIGN[r.pred], SIGN[r.sign],
               yes(r.pred == r.sign) if known else None, yes(r.early), yes(r.sustained), SIGN[r.actual],
               utc(r.entry_ms), r.entry/100, (r.low_ms/1000 if r.sign else None),
               (r.high_ms/1000 if r.sign else None), utc(r.first_ms), yes(r.prior), yes(r.restored),
               utc(r.touch), yes(r.wave), utc(r.wave_ms), SIGN[r.direction],
               SIGN[usd.at[r.d]] if r.rule == "Original" else None]


def overlap():
    rows = pd.read_csv(HERE/"pulse/precision/results/overlap.csv")
    for r in rows.itertuples(index=False):
        yield [WINDOW[r.window], r.minutes, {"all": "全部", "up": "上涨", "down": "下跌"}[r.group],
               "满足提前" if r.stage == "wave" else "且不晚于锚点", r.n, r.only_old, r.only_new,
               r.both, r.neither, r.old_ok, r.new_ok, r.old_opposite, r.new_opposite,
               r.old_missed, r.new_missed, r.correct_both]


def build(dest, bundle):
    data, summary, focus, timing, paired = bundle
    book = xlsxwriter.Workbook(dest, {"strings_to_urls": False, "strings_to_formulas": False})
    book.set_properties({"created": datetime(2026, 12, 30), "author": "BTC Research",
                         "title": "BTC 永续预警 · 方向和启动核对"})

    def fmt(**kw):
        return book.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "font_color": INK,
                                "valign": "vcenter", **kw})
    title = fmt(font_size=15, bold=True, font_color="white", bg_color=NAVY, indent=1)
    note = fmt(bg_color="#E2EEEF", indent=1)
    head = fmt(bg_color=TEAL, bold=True, font_color="white", align="center")
    neg = fmt(font_color=RED, bg_color="#FCEFEA")
    pos = fmt(font_color=TEAL, bg_color="#DEF4F0")
    kinds = {"t": "General", "i": "#,##0", "v": "0.00;[Red](0.00);0.00", "p": "0.00%",
             "s": "0.000", "u": "yyyy-mm-dd hh:mm:ss.000", "d": "yyyy-mm-dd hh:mm"}
    cells = {(a, b): fmt(num_format=spec, bg_color=("white" if b == 0 else SOFT),
                         align="center" if a in "tud" else "right")
             for a, spec in kinds.items() for b in (0, 1)}

    def page(name, caption, guide):
        sh = book.add_worksheet(name)
        sh.set_tab_color(TEAL if name in ("结论", "固定时点", "冲量时点", "触线路径") else NAVY)
        sh.hide_gridlines(2)
        sh.set_zoom(90)
        sh.set_landscape()
        sh.fit_to_pages(1, 0)
        sh.set_footer("&LBTCUSDT   /   历史模拟&R&P   /   &N")
        sh.merge_range(0, 0, 0, 9, caption, title)
        sh.set_row(0, 36)
        sh.merge_range(1, 0, 1, 9, guide, note)
        sh.set_row(1, 27)
        return sh

    def table(name, caption, guide, fields, rows, freeze=3, highlights=None):
        sh = page(name, caption, guide)
        sh.freeze_panes(3, freeze)
        sh.repeat_rows(0, 2)
        sh.set_row(2, 28)
        schema = [spec.split("/") for spec in fields.split()]
        for j, (label, kind, width) in enumerate(schema):
            sh.set_column(j, j, int(width))
            sh.write(2, j, label, head)
        last = 2
        for i, values in enumerate(rows, 3):
            last = i
            sh.set_row(i, 19)
            for j, (v, (_, kind, _)) in enumerate(zip(values, schema, strict=True)):
                sh.write(i, j, None if pd.isna(v) else v, cells[kind, i % 2])
        sh.autofilter(2, 0, last, len(schema)-1)
        for col, value, style in highlights or []:
            sh.conditional_format(3, col, last, col, dict(type="text", criteria="containing", value=value, format=style))

    home = page("结论", "BTCUSDT 永续  /  美元现货能否改善提前判向？",
                "仅历史模拟  ·  方向取模拟送达后 30 分钟的价格变化  ·  主窗 2023.12–2026.05，近期 2026.06–11，均已研究过。")
    home.freeze_panes(4, 2)
    home.set_column(0, 9, 15)
    home.set_column(0, 0, 19)
    home.set_column(8, 9, 18)

    def banner(i, text, style=note):
        home.merge_range(i, 0, i, 9, text, style)
        home.set_row(i, 25)

    def row(i, values, spec=None):
        for j, v in enumerate(values):
            home.write(i, j, v, head if spec is None else cells[spec[j], i % 2])
        home.set_row(i, 24)

    banner(2, "两项都未通过  /  目标为月均至少 20 条，2 与 5 分钟两档的整体、多头、空头正确率各至少 70%，且稳定超过同刻最强对照。", neg)
    row(3, ["区间和方法", "送达分钟", "月均条数", "命中数", "总条数", "方向正确率", "看多正确率", "看空正确率", "同刻 X", "单端7bp净均值"])
    i = 4
    for w in WINDOW:
        for c in ("Swap", "Pulse"):
            for lag in (2, 5):
                a = data[w, c, lag]
                row(i, [WINDOW[w]+" · "+CAL[c], lag, a["per_month"], a["correct"], a["n"], a["accuracy"],
                        a["long"], a["short"], a["base"], a["net7"]], "tiviippppv")
                i += 1
    banner(13, "原分钟口径  /  送达前未触线，送达后第 5–29 分钟首次单侧走出 20 bp，且 30 分钟后仍同向，记为持续启动。")
    row(14, ["送达延迟", "配对数", "冲量启动数", "对照启动数", "比例差", "95% 下界", "95% 上界", "冲量全体", "持续启动", "启动且判对"])
    for i, lag in enumerate((2, 5), 15):
        a = paired.loc[(lag, "sustained"), :]
        b = timing.loc[("primary", lag, "All"), :]
        row(i, [f"{lag} 分钟送达", a.n, a.issued, a.control, a["diff"], a.low, a.high, b.n, b.sustained,
                b.correct], "tiiipppiii")
    banner(17, "配对按冲量提醒所在月重抽 20,000 次。两档区间均跨零。2 个对照时点资料存疑，计未中。对照时点由之后的提醒回溯选取。")
    for i, text in enumerate((
        "先发和等待沿用旧日历，二者重叠。美元模型 USD 在原基线 X 上新增已按 USDT 汇率换算的现货价差。缺资料沿用 X。",
        "冲量按过去 120 天中罕见的 15 分钟相对变动选时。Lead 取变动方向。每条提醒有多档模拟延迟，不得相加为多条。",
        "固定时点和冲量时点可按决策时间、延迟、方向和改错筛选。逐月、同刻基线均含多空。所有时刻为 UTC。",
        "毛变动、资金费和费用后均值均为基点，1 bp 等于 0.01%。正资金费列值表示该方向支付。费用按首尾各自名义金额扣取。",
        "独立行情表以行情为分母。触线路径以时点为分母。持续启动不要求方向正确。对照无方向，空白格表示不适用或无样本。",
        "历史首笔成交只用作模拟计分参考，不代表可成交报价。未模拟用户的离场决策，未接入账户。"
    ), 19):
        banner(i, text)
    common = (" 延迟分/i/12 方向/t/11 总数/i/11 已判向/i/12 正确/i/11 正确率/p/13 较X改对/i/13 较X改错/i/13 有计分价/i/14"
              " 跨结算/i/12 毛变动/v/13 资金费/v/13 净7bp/v/13 净15bp/v/13")
    table("逐月", "01   /   逐月多空表现", "先发与等待使用 USD，冲量使用 Lead。月按决策时刻划分。统计量均按档位独立计算。",
          "区间/t/11 日历/t/11 年月/t/14" + common, kpis(focus, True))
    table("同刻基线", "02   /   在相同提醒时点比较方向", "B 只用币安量价，X 增加仓位，fade 或 Fade 逆过去一小时。空方向计为未命中。费用列为均值，单位 bp。",
          "区间/t/11 日历/t/11 规则/t/16" + common, kpis(summary, False))
    base = ("区间/t/10 日历/t/11 决策UTC/d/21 延迟分/i/12 预判/t/10 实际/t/10 命中/t/10 原X/t/10 较X/t/12 量价B/t/11 "
            "计划送达UTC/d/21 首笔时间UTC/u/27 首价USDT/v/15 30分首笔UTC/u/27 30分价USDT/v/16 毛变动/v/12 资金费/v/12 "
            "净7bp/v/13 净15bp/v/13 结算UTC/u/27 ")
    highlights = [(8, "改对", pos), (8, "改错", neg)]
    table("固定时点", "03   /   先发与等待 · 美元模型 USD",
          "预判采用 USD。P 和 J 是旧日历两类来源。原始美元对照 Raw 忽略汇率。价格单位 USDT，变动和费用为 bp。",
          base+"来源/t/11 回退X/t/12 原始美元/t/14", ledger(False), highlights=highlights)
    table("冲量时点", "04   /   另选时点 · 美元冲量 Lead",
          "2、5 分钟为预定档，7、10 分钟为压力检查。冲量单位 bp。排名计数指过去 120 日绝对变动不小于本次的合格记录数。",
          base+"冲量bp/v/12 历史条数/i/13 排名计数/i/13 美元模型/t/13", ledger(True), highlights=highlights)
    table("独立行情", "05   /   独立行情覆盖和漏报", "提前 5–30 分钟收到同向提醒计覆盖。漏报含报反与未报。按独立行情首次触线分钟的第 0 或 59 秒分别计分。",
          "区间/t/11 日历/t/11 规则/t/15 延迟分/i/12 触线秒/i/12 行情/t/11 行情数/i/12 同向/i/11 报反/i/11 未报/i/11 漏报/i/11 覆盖率/p/14",
          coverage())
    table("触线路径", "06   /   从送达首价重新观察启动",
          "送达前触线相对决策前收盘。送达后触线相对送达首价。分钟从 0 起算。独立行情的锚点仅为观察起点。普通对照无预测。",
          "区间/t/10 来源/t/14 决策UTC/d/21 延迟分/i/12 路径/t/24 持续启动/t/14 启动且判对/t/16 预判/t/10 计划送达UTC/d/21 "
          "送达前触线分/i/17 收到后触线分/i/17 首触方向/t/14 独立行情/t/14 观察锚点UTC/d/21 行情触线UTC/d/21 行情方向/t/14 "
          "送达位置/t/17 行情同向/t/13 已配对/t/12 对应冲量UTC/d/21", paths(), highlights=[(4, "资料存疑", neg)])
    table("时点配对", "07   /   冲量提醒与过去普通时点",
          "同星期、相近时刻、前 60 分钟波幅和成交笔数均在两倍以内。未配对保留。波幅单位 bp。此表仅供事后归因。",
          "区间/t/11 冲量UTC/d/21 匹配状态/t/22 对照UTC/d/21 相隔周/i/12 时差分/i/12 附近/i/11 量幅合格/i/12 间隔合格/i/12 "
          "冲量前波幅/v/15 冲量前笔数/i/15 对照前波幅/v/15 对照前笔数/i/15 距离/v/12", matches(), freeze=2)
    banner(26, "补验  /  先触表现与逐笔边界表仅供诊断。首触方向只看先到达 +0.2% 或 −0.2% 的一侧，满 30 分钟才到达不计入。")
    banner(27, "触线路径保留原分钟标签。逐笔边界另用首笔实际时刻复核计时及双触顺序，供同一批提醒逐条对照。")
    first = pd.read_csv(HERE/"pulse/precision/results/summary.csv")
    first = first.query("window=='primary' and minutes==5 and side=='all'").set_index("rule")
    row(29, ["主窗 · 5 分", "全部条数", "先触线", "未触线", "先触判对", "有触线中", "全体中", "提前触线", "提前判对", "持续且判对"])
    for i, (k, desc) in enumerate((("Original", "原先发 X"), ("USD", "先发加价差"), ("Lead", "冲量选时")), 30):
        a = first.loc[k]
        row(i, [desc, a.n, a.hit, a.none, a.first_ok, a.on_hit, a.on_all, a.early, a.early_ok, a.sustained_ok], "tiiiippiii")
    banner(34, "以上两列比例分别为先触判对数除以触线条数、全部条数。提前判对还须送达前未触线、首次触线距送达首笔至少 300 秒。")
    table("先触表现", "08   /   首先走出 0.2% 的方向",
          "有触线的正确率以触线条数为分母，全体命中率以全部条数为分母。先触只要选对第一侧。提前另需送达前未触线、首价后至少 300 秒。",
          "区间/t/11 方法/t/16 延迟分/i/12 方向/t/11 条数/i/11 触线/i/11 未触/i/11 先触判对/i/14 触线正确率/p/16 全体命中率/p/16 "
          "末价判对/i/13 仅先触对/i/13 仅末价对/i/13 提前/i/11 提前判对/i/13 持续启动/i/14 启动判对/i/13 行情覆盖/i/14 不晚于锚点/i/16 "
          "行情同向/i/13 时间排除/i/13", excursions())
    table("逐笔边界", "09   /   分钟内先后和实际延迟",
          "首触秒数相对送达首笔。无逐笔歧义时列安全上下界。时间留空表示无此事件或仅需分钟界限。恢复表示曾有标记，另用逐笔复算。",
          "区间/t/10 来源/t/14 决策UTC/d/21 延迟分/i/12 预判/t/10 先触/t/10 先触判对/t/14 提前/t/10 持续启动/t/14 末价方向/t/14 "
          "首笔UTC/u/27 首价USDT/v/15 触线下界秒/s/16 触线上界秒/s/16 精确首触UTC/u/27 送达前触线/t/16 恢复/t/10 "
          "行情分钟UTC/d/21 行情覆盖/t/14 精确行情UTC/u/27 行情方向/t/14 同刻USD/t/14", evidence())
    table("事件重合", "10   /   同一波独立行情，旧时点和新时点覆盖了多少",
          "旧为原先发 X，新为冲量。仅旧、仅新、双方、都没报合计等于独立行情总数。命中另要求方向正确。未命中含报反和未报。",
          "区间/t/10 延迟分/i/12 行情/t/10 条件/t/18 行情数/i/12 仅旧/i/11 仅新/i/11 双方/i/11 都没报/i/12 旧命中/i/11 新命中/i/11 "
          "旧报反/i/11 新报反/i/11 旧未命中/i/13 新未命中/i/13 都判对/i/12", overlap())
    book.close()


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir()
    from .chart import render
    data = collect()
    build(target/"btc-usd.xlsx", data)
    render(target/"btc-usd.png", data)
