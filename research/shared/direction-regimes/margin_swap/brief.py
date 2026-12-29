"""Render the frozen fixed-budget comparison as an original static statistical graphic."""
import json
from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle
import pandas as pd

HERE = Path(__file__).resolve().parent


def draw(path):
    base = HERE/"results"
    brief = pd.read_csv(base/"summary.csv").set_index(["window", "wait", "rule", "side"])
    step = pd.read_csv(base/"changes.csv").set_index(["window", "wait", "group"])
    same = json.loads((HERE/"overlap.json").read_text())["primary"]["coverage"]["0"]
    overall = brief.loc["primary", 2, "Swap", "all"]
    exchange = step.loc["primary", 2, "advanced"]
    w, h, dpi = 1200, 1870, 100
    ink, secondary, dark = "#132D36", "#3D5960", "#152F39"
    pale, paper, line = "#E5F1EE", "#FBFCF9", "#D0DFDA"
    green, rust = "#006C62", "#A43E27"
    fig = Figure(figsize=(w/dpi, h/dpi), dpi=dpi, facecolor=paper)
    c = FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set(xlim=(0, w), ylim=(h, 0))
    ax.axis("off")
    fs = [FontProperties(fname=f"/usr/share/fonts/opentype/noto/NotoSansCJK-{s}.ttc")
          for s in ("Regular", "Bold")]
    labels = []

    def txt(x, y, s, sz=29, fg=ink, weight=0, align="left"):
        t = ax.text(x, y, s, fontsize=sz*.72, color=fg, ha=align, va="center", fontproperties=fs[weight])
        labels.append(t)

    def box(x, y, a, b, color):
        ax.add_patch(Rectangle((x, y), a, b, color=color, linewidth=0, zorder=0))

    def rule(y):
        ax.plot([55, 1145], [y, y], color=line, lw=1.5)

    box(0, 0, w, 270, dark)
    txt(56, 50, "BTCUSDT 永续     /     币安行情与 Bitfinex 仓位     /     历史模拟", 27, "#BDE3D9", 1)
    txt(54, 125, "遇到仓位突变，值得提前预警吗？", 56, paper, 1)
    txt(56, 213, f"主窗 {int(overall.n)} 条，替换 {int(exchange.n)} 条。月均 {overall.n/30:.1f} 条，方向未达 70%。",
        33, paper)
    txt(55, 330, "01    收到后 30 分钟，方向对了多少次", 38, ink, 1)
    txt(55, 397, "时段 / 送达", 26, secondary)
    for x, text in [(502, "等下一条"), (780, "仓位突变先发"), (1127, "净增命中")]:
        txt(x, 397, text, 27, secondary, 1, "right")
    rule(432)
    for i, (win, lag) in enumerate([("primary", 2), ("primary", 5), ("recent", 2), ("recent", 5)]):
        a, b = [brief.loc[win, lag, method, "all"] for method in ("Wait", "Swap")]
        y = 482+89*i
        label = "主窗" if not i//2 else "近期"
        txt(55, y, f"{label} · {lag} 分钟", 31)
        txt(502, y, f"{a.accuracy:.2%}", 36, secondary, 0, "right")
        txt(780, y, f"{b.accuracy:.2%}", 39, ink, 1, "right")
        d = int(b.right-a.right)
        txt(1127, y, f"{d:+d} / {int(a.n)}", 35, green if d > 0 else rust, 1, "right")
        if i < 3:
            rule(y+45)
    box(0, 816, w, 454, pale)
    txt(55, 880, "02    主窗替换后，看多与看空的得失", 38, ink, 1)
    txt(55, 940, "按新提醒的方向分组，计算相对等待多判对或少判对的条数。", 28, secondary)
    x0, unit = 695, 29
    for i, (lag, side) in enumerate([(2, "long"), (2, "short"), (5, "long"), (5, "short")]):
        rec = step.loc["primary", lag, "advanced_"+side]
        text, gain = ("看多" if side == "long" else "看空"), int(rec.delta)
        y = 1017+i*64
        txt(55, y, f"{lag} 分钟  /  {text}  {int(rec.n)} 条", 29, ink)
        fg = green if gain > 0 else rust
        box(min(x0, x0+unit*gain), y-15, abs(gain)*unit, 30, fg)
        txt(x0+unit*gain+(17 if gain > 0 else -17), y, f"{gain:+d}", 30, fg, 1, "left" if gain > 0 else "right")
    ax.plot([x0, x0], [984, 1243], color=secondary, lw=1.5)
    txt(55, 1331, "03    独立行情，新增了几段，又丢了几段", 38, ink, 1)
    for x, name in [(55, "主窗送达"), (510, "新增抓到"), (793, "原有丢失"), (1127, "净变化")]:
        txt(x, 1407, name, 27, secondary, 1, "left" if x == 55 else "right")
    rule(1440)
    for i, key in enumerate(["2", "5"]):
        rec, y = same[key], 1484+i*78
        txt(55, y, key+" 分钟", 31)
        diff = rec["new_only"]-rec["lost"]
        for x, val in [(510, rec["new_only"]), (793, rec["lost"])]:
            txt(x, y, str(val), 35, ink, 1, "right")
        txt(1127, y, f"{diff:+d}", 35, green if diff > 0 else rust, 1, "right")
    rule(1608)
    both, clock = same["both"], same["both"]["minutes_earlier"]
    if both["common"] != clock.get("0"):
        raise ValueError("same-wave summary no longer supported")
    txt(55, 1661, f"两种方法、两档都抓到的 {both['common']} 段，提醒时间全部相同。", 34, ink, 1)
    txt(55, 1742, "主窗 2023.12–2026.05    /    近期 2026.06–11    /    两档分别计分", 27, secondary)
    txt(55, 1792, f"主窗共 {both['total']:,} 段。触及 0.2% 前 5 至 30 分钟同向收到才算抓到。", 27, secondary)
    txt(55, 1838, "计入资金费和单端 7 基点成本，两种方法持有半小时后平均都亏损。", 26, secondary)
    c.draw()
    bounds = [s.get_window_extent(c.get_renderer()) for s in labels]
    for i, b in enumerate(bounds):
        if b.x0 < 15 or b.y0 < 9 or b.x1 > w-15 or b.y1 > h-7:
            raise ValueError(("overflow", labels[i].get_text(), b.bounds))
        for k in range(i):
            if b.overlaps(bounds[k]):
                raise ValueError(("overlap", labels[i].get_text(), labels[k].get_text()))
    if path.exists():
        raise FileExistsError(path)
    c.print_png(str(path), metadata={"Software": "BTC research | RG-M1 per-slot comparison"})


if __name__ == "__main__":
    draw(Path(sys.argv[1]))
