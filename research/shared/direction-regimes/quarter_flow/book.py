"""Generate a static, filterable companion to the QF01 evidence. No macros or external links."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

import pandas as pd
import xlsxwriter

from .evidence import build, METRIC, WINDOW, SIDE, SIGN, WAVE, verify

INK, TEAL, RUST, GRAY = "#122E39", "#007565", "#A84629", "#465F67"
WHITE, AQUA, MIST, PAPER = "#FFFFFF", "#A9EBDB", "#E8EFEC", "#F4F7F6"
PERCENT = "0.00%"
PRICE = "#,##0.00"
POINTS = "+0.00;-0.00;0.00"
TIME = "yyyy-mm-dd hh:mm"
TICKS = "yyyy-mm-dd hh:mm:ss.000"
YES = {True: "是", False: "否"}
MAP = {"First": "季度＋永续", "Base": "仅永续"}


def time(t, china=False):
    return datetime.fromtimestamp(t/1000, tz=timezone.utc).replace(tzinfo=None)+timedelta(hours=8*china)


class Pages:
    def __init__(self, file):
        self.wb = xlsxwriter.Workbook(file, {"strings_to_urls": False, "strings_to_formulas": False})
        self.wb.set_properties({"title": "BTCUSDT 永续  |  季度成交与启动方向", "author": "BTC Research",
                                "created": datetime(2000, 1, 1), "comments": "Historical simulation QF01"})
        self.formats = {}

    def style(self, bg=WHITE, fg=INK, size=11, bold=False, align="center", pattern="", wrap=False):
        key = bg, fg, size, bold, align, pattern, wrap
        if key not in self.formats:
            params = dict(font_name="Microsoft YaHei", font_size=size, font_color=fg,
                          bg_color=bg, bold=bold, align=align, valign="vcenter", text_wrap=wrap)
            if pattern:
                params["num_format"] = pattern
            if align == "left":
                params["indent"] = 1
            self.formats[key] = self.wb.add_format(params)
        return self.formats[key]

    def sheet(self, name, widths, title, hint):
        ws = self.wb.add_worksheet(name)
        ws.hide_gridlines(2)
        ws.set_zoom(85)
        ws.set_landscape()
        ws.set_paper(9)
        ws.fit_to_pages(1 if len(widths) <= 15 else 2, 0)
        ws.set_margins(0.22, 0.22, 0.48, 0.48)
        ws.set_footer("&LQF01    /    BTCUSDT    /    历史模拟&R&P / &N")
        ws.set_tab_color(TEAL if name != "结论" else RUST)
        for i, width in enumerate(widths):
            ws.set_column(i, i, width)
        self.span(ws, 0, len(widths), title, INK, WHITE, 17, 42, True)
        self.span(ws, 1, len(widths), hint, MIST, GRAY, 11, 35)
        return ws

    def span(self, ws, line, cols, value, bg=MIST, fg=INK, size=11, height=31, bold=False):
        ws.set_row(line, height)
        ws.merge_range(line, 0, line, cols-1, value, self.style(bg, fg, size, bold, "left", wrap=True))

    def head(self, ws, line, names):
        ws.set_row(line, 35)
        for j, name in enumerate(names):
            ws.write(line, j, name, self.style(TEAL, WHITE, 10, True, wrap=True))

    def data(self, ws, i, values, formats, focus=()):
        ws.set_row(i, 23)
        for j, x in enumerate(values):
            selected = j in focus
            bg = ("#DAF0EA" if selected else MIST) if i % 2 else ("#EAF8F4" if selected else WHITE)
            fg = TEAL if selected else INK
            if isinstance(x, str) and x in ("错", "翻向", "否", "排名不足", "共同净量为零"):
                fg = RUST
            fmt = self.style(bg, fg, 10, selected, pattern=formats.get(j, ""))
            if x is None or pd.isna(x):
                ws.write_blank(i, j, None, fmt)
            else:
                ws.write(i, j, x, fmt)

    def table(self, name, title, hint, fields, widths, records, formats, focus, freeze=2):
        names = fields.split()
        verify(len(names) == len(widths), (name, len(names), len(widths)))
        ws = self.sheet(name, widths, title, hint)
        ws.freeze_panes(3, freeze)
        ws.repeat_rows(0, 2)
        ws.repeat_columns(0, freeze-1)
        self.head(ws, 2, names)
        size = 0
        for row in records:
            verify(len(row) == len(names), (name, len(row)))
            self.data(ws, 3+size, row, formats, focus)
            size += 1
        verify(size > 0, name)
        ws.autofilter(2, 0, 2+size, len(names)-1)


def front(book, src):
    ws = book.sheet("结论", [16, 13, 14, 13, 15, 14, 15, 15, 16, 14, 16],
        "QF01   /   两种季度合约的成交，对 BTC 永续启动方向帮助有限",
        "币安 BTCUSDT 永续   ·   主窗为 2023.12 至 2026.05，近期为 2026.06 至 2026.11。历史模拟，未接账户。")
    base, exact = src["original"], src["exact"]
    book.span(ws, 3, 11, "未达到 70%   /   5 分钟送达后，727 次提醒中有 255 次先向预期方向走出 0.20%。",
              "#F9E9DF", RUST, 13, 37, True)
    book.head(ws, 5, "区间 送达分钟 提醒数 首触对 可判数 未触线 首触正确率 首触对/全部 末价正确率 末价对照 严格提前对".split())
    for i, (w, minutes) in enumerate([("primary", 2), ("primary", 5), ("recent", 2), ("recent", 5)]):
        r = exact.loc[w, minutes, "all"]
        orig = base.loc[w, minutes, "First", "all"]
        ref = base.loc[w, minutes, "Base", "all"]
        values = [WINDOW[w], minutes, r.n, r.first_right, r.enrolled, r.no_hit, r.first_rate,
                  r.first_all, orig.accuracy, ref.accuracy, r.strict_exact]
        book.data(ws, 6+i, values, {j: PERCENT for j in (6, 7, 8, 9)}, (3, 6))
    book.span(ws, 11, 11, "主窗按方向拆开   /   每笔从参考首价开始观察 30 分钟。费用为名义金额的基点，已计资金费。", INK, WHITE, 12, 30, True)
    book.head(ws, 12, "判向 送达分钟 提醒数 首触对 可判数 首触正确率 末价对 末价正确率 同向波段 7点净均值 15点净均值".split())
    for i, (side, m) in enumerate([("long", 2), ("long", 5), ("short", 2), ("short", 5)]):
        a = exact.loc["primary", m, side]
        b = base.loc["primary", m, "First", side]
        book.data(ws, 13+i, [SIDE[side], m, a.n, a.first_right, a.enrolled, a.first_rate,
                             b.end_ok, b.accuracy, a.covered, b.net7, b.net15],
                  {5: PERCENT, 7: PERCENT, 9: POINTS, 10: POINTS}, (5,))
    notes = [
        "只删提醒的极限    多空在两个送达档的首触都达到 70%，即使事后挑选最多也只留 577 条，距 600 条仍少 23 条。详见「删选上限」。",
        "时效    5 分钟档有 224 条未触线。若两份季度线少最后 1 分钟，566 条仍同向通过，月均 18.87 条。详见「输入滞后」。",
        "频率    30 个主窗自然月中，20 个月有至少 20 条。近期 161 条中 110 条集中在 7、8 月。详见「逐月」。",
        "口径    末价对照使用相同的提醒时点和首触训练目标，判向只看永续。7 点和 15 点均为每一端的成本假设，表内是扣费后均值。",
        "复核    「逐条」按时点和模拟送达档筛选。主表使用逐笔边界修正，含一条 2 分钟档同根双触。原分钟口径保存在「同刻对照」。",
        "局限    历史区间多次用于研究。送达和交易费用均是情景，参考价格来自公开成交。材料不能证明真实推送、成交或个人结算的结果。"
    ]
    for n, note in enumerate(notes):
        book.span(ws, 18+n, 11, note, PAPER if n % 2 else MIST, GRAY, 11, 34)
    ws.freeze_panes(2, 0)
    ws.fit_to_pages(1, 1)


def summaries(book, src):
    monthly = src["monthly"]
    book.table("逐月", "01    /    每月有多少次机会，送达后还有多少次判对",
        "按 UTC 决策月统计。两个送达档复用同一批提醒，请筛选单一档后再相加。正确率须汇总分子与分母后计算。",
        "区间 决策月 送达分钟 提醒数 多 空 首触对 可判数 未触线 首触正确率 首触对/全部 末价对 末价正确率 对照末价率 严格提前对 同向波段 反向波段 滞后1分同向 滞后5分同向 重建翻向 7点净均值 15点净均值",
        [12, 15, 14, 13, 10, 10, 12, 12, 13, 16, 17, 12, 16, 16, 16, 14, 14, 19, 19, 14, 16, 16],
        ([WINDOW[r.window], r.month, r.minutes, r.n, r.long, r.short, r.hits, r.resolved, r.nohit, r.first_rate,
          r.first_all, r.half, r.end_rate, r.reference, r.strict, r.cover, r.opposite, r.same1, r.same5, r.flips,
          r.net7, r.net15] for r in monthly.itertuples()),
        {9: PERCENT, 10: PERCENT, 12: PERCENT, 13: PERCENT, 20: POINTS, 21: POINTS}, (3, 9), 3)
    labels = "区间 送达分钟 输入滞后分 同向条数 月均 首触对 可判数 首触正确率 末价对 末价正确率 严格提前对 同向波段 漏报 7点净均值 15点净均值"
    book.table("输入滞后", "02    /    只把两份季度输入向过去移，原提醒还有几条成立",
        "0 分为原名单。保持决策时间、永续特征、排名历史、模型和冷却不变。每行是同向通过的子集，不能相加。",
        labels, [12, 15, 17, 14, 12, 12, 12, 16, 12, 16, 16, 15, 13, 16, 16],
        ([WINDOW[r.window], r.minutes, r.lag_input, r.n, r.monthly, r.hits_exact, r.resolved_exact,
          r.exact_rate, r.end_ok, r.accuracy, r.extended, r.covered, WAVE[r.window]-r.covered, r.net7, r.net15]
         for r in src["latency"].itertuples()),
        {4: PRICE, 7: PERCENT, 9: PERCENT, 13: POINTS, 14: POINTS}, (4, 7))
    gate = []
    for r in src["limits"].itertuples():
        part = src["sides"]
        sides = part[(part.window == r.window) & (part.rule == r.rule) & (part.metric == r.metric)].set_index("side")
        gate.append([WINDOW[r.window], MAP[r.rule], METRIC[r.metric], r.total, r.target, sides.loc["long","ceiling"],
                     sides.loc["short","ceiling"], r.ceiling, r.ceiling_per_month, r.ceiling-r.target,
                     r.first2_ok, r.first2_n, r.first5_ok, r.first5_n, r.end2_ok, r.end5_ok])
    book.table("删选上限", "03    /    如果事后知道答案，保留多少提醒还能满足 70%",
        "事后上界，不可用作预警。两档都须满足，原方向固定。首触只在可辨时计分。后六列是一种达到上限的组合，末价分母为保留总数。",
        "区间 判向模型 约束 原始条数 目标条数 多头上限 空头上限 保留总数 月均上限 相对目标 2分首触对 2分可判 5分首触对 5分可判 2分末价对 5分末价对",
        [12, 19, 17, 14, 14, 13, 13, 14, 14, 14, 15, 15, 15, 15, 15, 15],
        gate, {8: PRICE, 9: "+0;-0;0"}, (7, 8), 3)
    rules = {**MAP, "Close": "按末价训练", "WithP": "顺永续", "AgainstP": "逆永续", "WithQ": "顺季度",
             "AgainstQ": "逆季度", "Fade15": "逆15分钟", "Fade60": "逆60分钟", "Long": "恒多", "Short": "恒空"}
    comp = src["summary"]
    comp = comp[(comp.clock == "Q") & comp.rule.isin(rules) & (comp.side == "all")]
    book.table("同刻对照", "04    /    在同一组时点上换方向，按原分钟口径比较",
        "与预案一致。首触同根双触、缺损均单列，不用来推断方向。无方向在固定分母上计未对。双端成本仅对有方向且有价的记录计算。",
        "区间 送达分钟 规则 说明 时点数 有方向 末价对 末价正确率 首触对 可判数 首触正确率 同根双触 缺损 未触线 7点净均值 15点净均值",
        [12, 15, 19, 20, 13, 12, 13, 16, 14, 13, 16, 15, 12, 14, 16, 16],
        ([WINDOW[r.window], r.minutes, r.rule, rules[r.rule], r.n, r.issued, r.end_ok, r.accuracy, r.first_ok,
          r.resolved, r.first_accuracy, r.both, r.unknown, r.untouched, r.net7, r.net15] for r in comp.itertuples()),
        {7: PERCENT, 10: PERCENT, 14: POINTS, 15: POINTS}, (7, 10), 3)
    paired = src["paired"].query("metric == 'sustained'")
    book.table("波动配对", "05    /    先不判断涨跌，只问会不会出现持续波动",
        "两种配对均只向过去找。市场配对另匹配永续波动和成交压力。区间为原提醒月整块抽样的 98.75% 区间，近期不计算区间。",
        "区间 配对条件 送达分钟 配成对数 未配提醒 提醒持续 对照持续 提醒率 对照率 差值百分点 下界百分点 上界百分点",
        [12, 20, 15, 15, 15, 15, 15, 14, 14, 18, 18, 18],
        ([WINDOW[r.window], "时钟与市场" if r.group == "market" else "时钟", r.minutes, r.n,
          int(src["exact"].loc[r.window, 5, "all"].n)-r.n, r.treated, r.control, r.treated/r.n,
          r.control/r.n, r.delta_pp, r.lo, r.hi] for r in paired.itertuples()),
        {7: PERCENT, 8: PERCENT, 9: POINTS, 10: POINTS, 11: POINTS}, (9,), 3)


def decision_rows(frame):
    for r in frame.itertuples():
        link = "同向" if r.covered else "反向" if r.opposite else "未匹配"
        yield [WINDOW[r.window], time(r.d), time(r.d, True), r.minutes, SIGN[r.First], SIGN[r.Base],
               time(r.entry_ms), r.entry/100, time(r.end_ms), r.end/100, SIGN[r.side_exact],
               "未触线" if not r.enrolled else "对" if r.first_right else "错",
               "对" if r.end_ok else "错", r.first_exact if r.enrolled else None,
               YES[r.before_exact >= 0], YES[r.timely == 1], YES[r.strict_exact == 1],
               link, time(r.wave_start) if r.valid_wave else None, r.lag1, r.lag5,
               SIGN[r.revised], r.First*r.move, r.First*r.fee, r.net7, r.net15]


def raw_rows(frame):
    for r in frame[frame.minutes == 5].itertuples():
        yield [WINDOW[r.window], time(r.d), r.u_contract, r.c_contract, r.age_ms/1000,
               r.p/10000, r.u/10000, r.c/10000, r.q/10000, r.n, r.ge, r.z_First/1e8,
               SIGN[r.First], SIGN[r.revised], YES[bool(r.any_changed)], r.lag1, r.lag5]


def ledgers(book, src):
    book.table("逐条", "06    /    原始方向、送达价、首触与净变动",
        "每个时点两行。除标注的北京时间外均为 UTC。价格为 USDT。最后四列单位均为基点，资金费为正表示支付。请用表头筛选。",
        "区间 决策UTC 决策北京时间 送达分钟 预测 对照 首笔时间UTC 首价 末笔参考时间UTC 末价 首触方向 首触判断 末价判断 首触分钟 送达前触线 提前满5分 严格提前对 波段匹配 波段触线分钟UTC 滞后1分 滞后5分 重建预测 毛变动 资金费 净7点 净15点",
        [11, 24, 24, 15, 10, 10, 30, 16, 30, 16, 15, 15, 15, 15, 16, 16, 16, 16, 24, 20, 20, 15, 14, 14, 14, 14],
        decision_rows(src["rows"]), {1: TIME, 2: TIME, 6: TICKS, 7: PRICE, 8: TICKS, 9: PRICE,
                                    18: TIME, 22: POINTS, 23: "0.00000", 24: POINTS, 25: POINTS}, (4, 11), 4)
    book.table("输入", "07    /    两份交割合约、成交强度和逐笔重算",
        "每个提醒一行。净量已经按各合约历史尺度标准化。成交距边界（秒）取两个合约较大值，不能当作数据传输延迟。",
        "区间 决策UTC U本位合约 币本位合约 成交距边界秒 永续P U本位 币本位 共同Q 参照数 不低于本次 得分差 预测 重建预测 输入有变 滞后1分 滞后5分",
        [12, 24, 23, 23, 18, 13, 13, 13, 13, 13, 16, 17, 12, 14, 14, 20, 20],
        raw_rows(src["rows"]), {1: TIME, 4: "0.000", 5: "0.0000", 6: "0.0000", 7: "0.0000",
                                8: "0.0000", 11: "0.00000000"}, (8, 12), 2)


def definitions(book):
    ws = book.sheet("口径", [23, 26, 26, 26, 26, 26],
                    "08    /    如何核查一条提醒", "每个决策时间唯一标识一条原提醒。跨表请用 UTC 决策时间和送达分钟对应。")
    terms = [
        ("样本", "历史数据来自币安公开档案。按半年滚动，用此前 540 天训练并留出至少一天。主窗和近期独立报告，历史已被研究过。"),
        ("提醒时刻", "每 5 分钟只读已收盘行情，再留 1 分钟作数据处理。原始方向在决策时刻冻结。表内 2 或 5 分钟从决策时刻起算。"),
        ("季度输入", "两个合约同一到期日。最近 15 分钟主动净量除以前 7 天同长度净量的均方根。同号取绝对值较小者，异号取零。"),
        ("筛选与排名", "滚动 120 天有至少 4,096 个合格点，非零共同强度此前大于等于本次的点少于 150 个。冷却 60 分钟，多空共用。"),
        ("判向和对照", "First 分开估计两档都先向上及都先向下的得分，取差值符号。差值不能直接当作胜率。Base 在同一时刻仅用永续特征。"),
        ("参考价格", "入场参考价使用计划送达后 10 秒内首笔。末价用计划送达满 30 分钟后 10 秒内首笔。两者都来自市场公开成交。"),
        ("首触", "从首价先涨或先跌 20 基点。首触分钟从 0 开始。首触正确率分母只含可辨者，首触对占全部提醒另算。未触线保留在明细中。"),
        ("提前与持续", "从决策前一根收盘到送达前不能触及任一侧。首次触线在参考首笔满 5 分钟后至第 29 分钟才算提前，方向正确且末价仍在该侧才算严格提前对。"),
        ("独立波段", "每 5 分钟独立取观察锚点。首触不早于第 5 分钟，半小时末价仍同向至少 20 基点，按触线时刻间隔 60 分钟去重。"),
        ("波段匹配", "收到领先触线 5 至 30 分钟。漏报含反向和无匹配。主窗 13,418 段，近期 2,479 段。匹配率与逐条提醒的正确率分母不同。"),
        ("费用", "1 基点等于 0.01%。按首价名义计算方向变动，扣跨越的实际资金费及进出两端假设成本。例，7 点一栏双端合计约 14 基点。"),
        ("数据修订", "重建预测仅替换季度成交量并按原时间块重估，保留原缺档。原判向不变。输入有变列仅指该提醒本身的两份标准化季度输入。"),
        ("数据时效", "输入滞后只改变本次两份季度线的截止时间，重算净量、尺度、排名比较和方向，不找替代提醒。它与手机通知延迟分开。"),
        ("计数极限", "在每组相同结局中找出可保留条数并另作整数证明。未触线不进该档首触分母，保留总数可计入这些提醒。只讨论固定方向的历史删选。"),
        ("材料位置", "原始锁定方向见 lock/calls.csv。模拟价格见 results/joined.csv.gz。边界修正见 exact/times.csv.gz。上界见 limits/。"),
    ]
    for i, (label, desc) in enumerate(terms, 3):
        ws.set_row(i, 42)
        ws.write(i, 0, label, book.style(TEAL if i % 2 else INK, WHITE, 11, True))
        ws.merge_range(i, 1, i, 5, desc, book.style(PAPER if i % 2 else WHITE, GRAY, 11, False, "left", wrap=True))
    ws.freeze_panes(2, 1)
    ws.fit_to_pages(1, 1)


def generate(file, bundle):
    with file.open("xb") as out:
        book = Pages(out)
        front(book, bundle)
        summaries(book, bundle)
        ledgers(book, bundle)
        definitions(book)
        book.wb.close()


if __name__ == "__main__":
    generate(Path(sys.argv[1]), build())
