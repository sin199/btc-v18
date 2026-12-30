"""Static research workbook. All rows are historical simulation. No macros or external links."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import sys

import xlsxwriter

from .common import HERE, ensure, verify
from .portable import table

PERIOD = {"primary": "主窗", "recent": "近期"}
METHOD = {"Flow": "加入期权", "Control": "不含净量", "Stale": "滞后5分", "Prior": "前15分",
          "Base": "原永续", "First": "原季度", "Agree": "双类同向"}
LABEL = {"long": "多", "short": "空", "all": "合计"}
SIGN = {1: "多", -1: "空", 0: "无"}
NAVY, TEAL = "#132F43", "#00695C"


def style(book):
    font = {"font_name": "Microsoft YaHei", "font_size": 10, "valign": "vcenter"}
    make = lambda **props: book.add_format({**font, **props})
    return dict(title=make(font_color="white", bg_color=NAVY, bold=True, font_size=16, indent=1),
                note=make(font_color="#305063", bg_color="#E5F3F3", indent=1, text_wrap=True),
                head=make(font_color="white", bg_color=TEAL, bold=True, align="center", text_wrap=True),
                cells=[{name: make(font_color=NAVY, align="center", num_format=fmt, bg_color=color)
                        for name, fmt in {"text": "General", "count": "#,##0", "pct": "0.00%",
                                          "bp": "+0.00;-0.00;0.00", "price": "#,##0.00",
                                          "time": "yyyy-mm-dd hh:mm:ss.000", "num": "0.00"}.items()}
                       for color in ("#FFFFFF", "#F1F6F8")])


def make_sheet(wb, style, name, title, note, labels, formats, data, freeze=3):
    sh = wb.add_worksheet(name)
    sh.hide_gridlines(2)
    sh.set_zoom(90)
    sh.set_landscape()
    sh.set_tab_color(TEAL if name in ("结论", "逐条核对") else "#56829C")
    sh.set_row(0, 36)
    sh.set_row(1, 44)
    sh.set_row(2, 35)
    sh.freeze_panes(3, freeze)
    cols, types = labels.split(), formats.split()
    ensure(len(cols) == len(types) and data, "sheet schema")
    sh.merge_range(0, 0, 0, min(len(cols)-1, 9), title, style["title"])
    sh.merge_range(1, 0, 1, min(len(cols)-1, 9), note, style["note"])
    sh.write_row(2, 0, cols, style["head"])
    for i, (col, fmt) in enumerate(zip(cols, types, strict=True)):
        width = 28 if fmt == "time" else max(13, len(col)*2+4)
        if col in ("方法", "比较对象", "最佳同刻对照"):
            width = max(width, 19)
        sh.set_column(i, i, width)
    for i, vals in enumerate(data):
        ensure(len(vals) == len(cols), ("sheet", name, i))
        sh.set_row(i+3, 20)
        for j, value in enumerate(vals):
            if isinstance(value, str) and types[j] != "text" and value:
                value = float(value)
            sh.write(i+3, j, None if value == "" else value, style["cells"][i % 2][types[j]])
    sh.autofilter(2, 0, len(data)+2, len(cols)-1)
    sh.repeat_rows(0, 2)
    sh.fit_to_pages(1, 0)
    sh.set_footer("&LBTCUSDT   /   OF01    历史模拟&R&P / &N")


def history(p):
    def at(key):
        return datetime.fromtimestamp(int(p[key])/1000, timezone.utc).replace(tzinfo=None)
    def side(key):
        return SIGN[int(p[key])]
    s, target = int(p["Flow"]), int(p["side"])
    x, y = int(p["entry"]), int(p["end"])
    if target == 0:
        event = "未触线"
    elif target == s:
        event = "判对" if s == int(p["Control"]) else "改对"
    else:
        event = "判错" if s == int(p["Control"]) else "改错"
    gross = s*float(p["move"])
    fee = s*float(p["expense"])
    cash = lambda c: gross-fee-c*(x+y)/x if s else None
    return [PERIOD[p["window"]], p["clock"], at("d"), at("d")+timedelta(hours=8), p["minutes"],
            at("entry_ms"), x/100, side("Flow"), side("Control"), side("Base"), side("Agree"),
            side("side"), event, p["first_min"] if int(p["first_min"]) >= 0 else "",
            "是" if int(p["pre"]) >= 0 else "否", "是" if int(p["ready"]) else "否",
            *[side(k) for k in ("dir_1", "dir_5", "dir_15", "actual")], y/100, gross, fee, cash(7), cash(15)]


def run(out):
    verify("ORIGIN", "DATA", "LOCK", "RESULT", "INFO")
    ensure(not out.exists(), "new workbook required")
    root = HERE/"results"
    summary = table(root/"summary.csv")
    status = json.loads((root/"gates.json").read_text())["candidate"]
    with xlsxwriter.Workbook(out, {"strings_to_formulas": False, "strings_to_urls": False}) as wb:
        wb.set_properties({"title": "OF01 期权成交与永续首触方向复核", "author": "BTC Research",
                           "created": datetime(2026, 12, 30)})
        theme = style(wb)
        def sheet(*args):
            make_sheet(wb, theme, *args)
        frame = lambda r: [PERIOD[r["window"]], r["clock"], METHOD.get(r["method"], r["method"]), r["minutes"]]
        word = "进入下一轮复查" if status else "未达到候选标准"
        sheet("结论", "BTCUSDT 永续   /   OF01   ·   "+word,
              "主窗 2025.06–2026.05，近期 2026.06–11。P 为主检验，Q 仅作参照。送达为决策后分钟数。"
              "首触率按可辨方向计，全提醒按发出数计。两档和两条日历不能相加。所有结果仅为历史模拟。",
              "阶段 选时 方法 送达 发出 可辨 判对 首触率 全提醒 末价率 净7bp 净15bp",
              "text text text count count count count pct pct pct bp bp",
              [frame(r)+[r[x] for x in "sent resolved first_right first_rate first_per_sent end_rate net7_bp net15_bp".split()]
               for r in summary if r["side"] == "all" and r["method"] in METHOD])
        sheet("多空与时效", "多空、触线时点与末价",
              "收到后 30 分钟内先到 ±20 基点为首触。太快指首触距离模拟入场不足 5 分钟。严格通过要求收到之前没触线、收到至少 5 分钟后才首触、方向正确且末价仍同向。7 和 10 分钟档为分钟近似。",
              "阶段 选时 方法 送达 方向 发出 可辨 无触线 判对 首触率 送达前触线 太快 严格通过 1分钟 5分钟 15分钟 30分钟",
              "text text text count text count count count count pct count count count pct pct pct pct",
              [frame(r)+[LABEL[r["side"]]]+[r[k] for k in ("sent resolved no_touch first_right first_rate before "
                        "too_fast strict rate_1 rate_5 rate_15 end_rate").split()] for r in summary if r["method"] in METHOD])
        sheet("改向对照", "同刻比较   /   哪些方向被改对或改错",
              "全量或双类同向子集使用完全相同的时点。首触比较只计可辨记录，末价比较用全部时点。同刻基线沉默记未对。净改善是改对减改错，差值是净改善除以比较数量。",
              "阶段 选时 送达 范围 口径 比较对象 比较数量 改对 改错 净改善 差值",
              "text text count text text text count count count count pct",
              [[PERIOD[r["window"]], r["clock"], r["minutes"], "全量" if r["subset"] == "all" else "双类同向",
                "首触" if r["measure"] == "first" else "末价", METHOD.get(r["control"], r["control"]),
                r["n"], r["corrected"], r["broken"], r["change"], r["delta"]] for r in table(root/"paired.csv")])
        sheet("波段漏报", "独立波段   /   提醒有没有赶上",
              "按真实波段方向分组。模拟收到在触线前 5 至 30 分钟且方向相符计抓到。漏报含反向和沉默。锚点前抓到进一步要求不晚于独立波段的观察起点。覆盖率的分母是全部符合定义的波段。",
              "阶段 选时 方法 送达 波段方向 波段数 抓到 反向 沉默 漏报 覆盖率 锚点前抓到",
              "text text text count text count count count count count pct count",
              [frame(r)+[LABEL[r["side"]]]+[r[k] for k in
               "waves right opposite silent missed recall correct_by_anchor".split()]
               for r in table(root/"waves.csv") if r["method"] in METHOD])
        sheet("逐月", "按决策月检查   /   UTC",
              "零提醒或零触线时，相应比率留空。可按阶段、选时、方法、延迟和多空筛选。净7bp、净15bp分别计进出各 7 或 15 基点及跨过的资金费，单位为基点。",
              "阶段 选时 方法 送达 月份 方向 发出 可辨 判对 首触率 全提醒 末价率 净7bp 净15bp",
              "text text text count text text count count count pct pct pct bp bp",
              [frame(r)+[r["month"], LABEL[r["side"]]]+[r[k] for k in
               "sent resolved first_right first_rate first_per_sent end_rate net7_bp net15_bp".split()]
               for r in table(root/"monthly.csv")])
        sheet("逐条核对", "逐条核对   /   同一提醒会出现四个延迟档",
              "决策时间同时列 UTC 和北京时间，入场为 UTC。首触分钟从 0 算，空白为无触线。改对、改错相对不含期权净量的 Control。"
              "提前指收到前未碰线且首触至少晚 5 分钟。费用为正表示支付，负值表示收取。价格单位为 USDT。",
              "阶段 选时 决策UTC 决策北京时间 送达 入场UTC 入场价 加入期权 不含净量 原永续 双类同向 首触方向 判定 首触分钟 送达前触线 提前 1分钟 5分钟 15分钟 30分钟 末价 毛基点 资金费基点 净7bp 净15bp",
              "text text time time count time price text text text text text text count text text text text text text price bp bp bp bp",
              [history(r) for r in table(root/"paths.csv.gz")], 2)
    print(out.name, out.stat().st_size)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
