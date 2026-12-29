"""Single-page research graphic. All values come from the published aggregate tables."""
from pathlib import Path
import json

import matplotlib
matplotlib.use("Agg")
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle
from matplotlib.backends.backend_agg import FigureCanvasAgg

import pandas as pd


def panels(home):
    def rows(path, **match):
        frame = pd.read_csv(home/path)
        keep = pd.Series(True, index=frame.index)
        for key, val in match.items():
            keep &= frame[key] == val
        return frame.loc[keep].set_index(["arm", "wait"], verify_integrity=True)
    primary = dict(window="primary", age=5)
    all_x = dict(**primary, method="X")
    t = rows("results/summary.csv", **all_x, side="all")
    up = rows("results/summary.csv", **all_x, side="long")
    down = rows("results/summary.csv", **all_x, side="short")
    base = rows("results/summary.csv", **primary, method="B", side="all")
    changes = rows("results/corrections.csv", **primary, by_X="all", reference="B")
    wave = rows("coverage/waves.csv", **all_x, group="all", edge=0)
    lead = rows("lead/breakdown.csv", window="primary", method="X")
    return [(a, w, *(x.loc[(a, w)] for x in (t, up, down, base, changes, wave, lead)))
            for a in ["P", "J"] for w in [2, 5]]


def figure(home, path):
    data = panels(home)
    verdict = json.loads((home/"results/decision.json").read_text())["primary"]
    count = sum(v["passed"] for v in verdict.values())
    w, h, dpi = 1200, 1830, 100
    paper, ink, soft, faint = "#FAFBF8", "#132D36", "#435E65", "#CFDCD8"
    teal, pale, coral = "#006D66", "#E5F3EE", "#A23F23"
    fig = Figure(figsize=(w/dpi, h/dpi), dpi=dpi, facecolor=paper)
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set(xlim=(0, w), ylim=(h, 0))
    ax.axis("off")
    font = [FontProperties(fname=str(Path("/usr/share/fonts/opentype/noto")/
                                     f"NotoSansCJK-{x}.ttc")) for x in ("Regular", "Bold")]
    items = []

    def label(x, y, text, px, color=ink, bold=False, align="left", space=None):
        t = ax.text(x, y, text, fontsize=px*72/dpi, va="center", ha=align, color=color,
                    fontproperties=font[int(bold)])
        items.append((t, space))

    def line(x, y, u, v, color=faint, size=1.0, style="-"):
        ax.plot([x, u], [y, v], color=color, linewidth=size, linestyle=style,
                solid_capstyle="butt", zorder=0.5)

    def fill(x, y, width, height, color):
        ax.add_patch(Rectangle((x, y), width, height, color=color, lw=0, zorder=0))

    def table(y, labels, values, edges, high=()):
        height = 61
        fill(54, y-27, 1092, 54, ink)
        for x, txt in zip(edges, labels, strict=True):
            label(x, y, txt, 25, paper, True, "center")
        for j, row in enumerate(values):
            yc = y+height*(j+1)
            if j >= 2:
                fill(54, yc-30, 1092, height, pale)
            if j == 2:
                line(54, yc-30, 1146, yc-30, teal, 1.4)
            for i, (x, txt) in enumerate(zip(edges, row, strict=True)):
                label(x, yc, txt, 29, teal if i in high else ink, i in high or i == 0, "center")
            line(54, yc+30, 1146, yc+30)

    fill(0, 0, w, 252, ink)
    fill(58, 45, 52, 7, "#63D4B0")
    label(131, 48, "BTCUSDT   /   永续合约     •     历史模拟     /     RG-M1", 25, "#A5E4D0", True)
    label(1140, 48, "2023.12 — 2026.05", 25, paper, False, "right")
    label(54, 129, "多空仓位能改善方向预判吗？", 63, paper, True)
    label(58, 211, "同一提醒模拟两种送达延迟，比较收到时与 30 分钟后的公开首笔成交价。", 28, paper)
    label(55, 305, "01    方向准确率", 37, ink, True)
    label(1143, 304, f"满足全部研究条件    {count} / 2 组", 28, teal if count else coral, True, "right")
    for j, (_, _, r, _, _, _, _, _, _) in enumerate(data[::2]):
        p = 55+565*j
        a = ["P   沿用上轮时点", "J   窄幅内仓位突变"][j]
        label(p, 365, a, 28, teal, True)
        label(p, 407, f"{int(r.n):,} 次候选    月均 {r.issued/30:.1f} 条有方向", 27, soft)
    line(55, 451, 1145, 451)
    left, end, width = 290, 950, 660
    low = min(.3, min(min(x[2].rate, x[5].rate) for x in data)-.02)
    high = max(.8, max(max(x[2].rate, x[5].rate) for x in data)+.02)

    def pos(x):
        return left+width*(x-low)/(high-low)

    label(55, 490, "组别  /  送达", 25, soft, True)
    label(1142, 490, "加入仓位数据", 25, soft, True, "right")
    for tick in [.3, .4, .5, .6, .7, .8]:
        c = coral if tick == .7 else soft
        label(pos(tick), 490, f"{tick:.0%}", 26, c, tick == .7, "center")
        line(pos(tick), 519, pos(tick), 778, coral if tick == .7 else faint,
             1.5 if tick == .7 else 1, "--" if tick == .7 else "-")
    paired, lead = [], []
    for j, (arm, wait, s, long, short, b, c, wave, f) in enumerate(data):
        y = 551+65*j
        short_tag = f"{arm}  +{wait}分"
        label(55, y, f"{arm}     +{wait} 分钟", 30, ink, True)
        label(1144, y, f"{s.rate:.2%}", 34, teal, True, "right")
        line(left, y, end, y, faint, 1.1)
        ax.scatter([pos(b.rate)], [y-8], s=110, marker="s", color=soft, linewidths=0, zorder=3)
        ax.scatter([pos(s.rate)], [y+8], s=145, color=teal, linewidths=0, zorder=3)
        paired.append([short_tag, f"{long.rate:.1%}", f"{short.rate:.1%}", f"{b.rate:.1%}",
                       f"{c.fixed:.0f} / {c.damaged:.0f}", f"{c.gain:+.0f}"])
        lead.append([short_tag, f"{f.eligible:.0f}", f"{f.hit:.0f}", f"{wave.aligned:,.0f}",
                     f"{wave.missed:,.0f}", f"{s.net7:+.2f}"])
        if not (int(c.gain) == int(s.right-b.right) and s.early_right == f.hit):
            raise ValueError("chart does not reconcile")
    ax.scatter([69], [816], marker="s", color=soft, s=120)
    label(94, 816, "只用币安量价判向", 26, soft)
    ax.scatter([443], [816], color=teal, s=133)
    label(468, 816, "加入 Bitfinex 多空仓位", 26, teal)
    label(1145, 816, "虚线为 70% 目标", 26, coral, False, "right")
    label(55, 898, "02    加入仓位数据后，多空各有多准？", 37, ink, True)
    table(974, ["组别", "看多命中率", "看空命中率", "量价总体", "改对 / 改错", "净增"],
          paired, [142, 334, 528, 705, 906, 1081], [5])
    label(55, 1310, "03    提前量、漏报与成本", 37, ink, True)
    label(1145, 1310, f"独立行情共 {int(data[0][7].total):,} 段", 26, soft, False, "right")
    table(1384, ["组别", "可提前¹", "提前猜对", "覆盖行情²", "漏报行情", "净基点³"],
          lead, [142, 333, 515, 710, 894, 1072], [2])
    for i, txt in enumerate([
            "¹  送达前未触线，送达后第 5–29 分钟首触单侧 20 基点且终点同向。单位为次。",
            "²  独立分母。触线分钟起点前 5–30 分钟有同向提醒算覆盖。单位为段。",
            "³  每次平均值，首尾各扣 7 基点并计资金费。仓位滞后 5 分钟，未实测发布延迟。"]):
        label(55, 1743+(i-1)*43, txt, 23.6, soft, space=1100)
    canvas.draw()
    for txt, room in items:
        bb = txt.get_window_extent(canvas.get_renderer())
        if (room and bb.width > room) or bb.x0 < 0 or bb.x1 > w or bb.y0 < 0 or bb.y1 > h:
            raise ValueError("text out of bounds: "+txt.get_text())
    canvas.print_png(str(path), metadata={"Software": "BTC research | RG-M1"})
    fig.clear()
