"""Single-page Chinese evidence figure. Units are display pixels."""
from pathlib import Path
from tempfile import TemporaryDirectory

from fontTools.ttLib import TTFont
import pandas as pd
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import FancyBboxPatch, Circle, Rectangle

W, H, DPI = 1200, 1740, 120
DARK, INK, MUTED = "#102E44", "#143449", "#506579"
PAPER, GREY, MINT = "#F0F5F6", "#D4E0E4", "#97E4D4"
TEAL, RED, WHITE = "#006F68", "#B1412E", "#FFFFFF"


def render(path, bundle):
    with TemporaryDirectory() as scratch:
        fonts = []
        for weight in ("Regular", "Bold"):
            source = Path("/usr/share/fonts/opentype/noto")/f"NotoSansCJK-{weight}.ttc"
            font = TTFont(source, fontNumber=2)
            local = Path(scratch)/(weight+".otf")
            font.save(local)
            font.close()
            fonts.append(local)
        draw(path, bundle, fonts)


def draw(path, bundle, fonts):
    data = bundle[0]
    fig = plt.figure(figsize=(W/DPI, H/DPI), dpi=DPI, facecolor=PAPER)
    ax = fig.add_axes((0, 0, 1, 1), xlim=(0, W), ylim=(H, 0))
    ax.axis("off")

    def label(x, y, value, size=26, color=INK, strong=False, align="left"):
        font = FontProperties(fname=fonts[int(strong)], size=size*72/DPI)
        ax.text(x, y, value, fontsize=size*72/DPI, color=color, fontproperties=font,
                ha=align, va="center", zorder=5)

    def tile(y, height):
        ax.add_patch(FancyBboxPatch((38, y), W-76, height, boxstyle="round,pad=0,rounding_size=26",
                                    linewidth=0, facecolor=WHITE))

    def line(x0, y0, x1, y1, color=GREY, weight=1.2, style="-"):
        ax.plot([x0, x1], [y0, y1], color=color, lw=weight, ls=style, solid_capstyle="round")

    def dot(x, y, color, radius=9):
        ax.add_patch(Circle((x, y), radius, fc=color, ec=WHITE, lw=1.2, zorder=4))

    def pct(n):
        return f"{100*n:.2f}%"

    ax.add_patch(Rectangle((0, 0), W, 253, color=DARK))
    label(70, 51, "BTCUSDT   /   币安永续    ·    方向研究", 26, MINT, True)
    label(1130, 51, "2023.12 — 2026.05  UTC", 24, MINT, False, "right")
    label(68, 125, "美元现货未能提高预警方向正确率", 56, WHITE, True)
    label(70, 200, "30 个月历史模拟   /   以送达后 30 分钟的涨跌计分   /   两项均未达 70% 目标", 28, WHITE)

    tile(280, 548)
    label(76, 334, "01    收到提醒后，方向有多准？", 35, DARK, True)
    label(76, 393, "方法与送达延迟", 24, MUTED)
    label(382, 393, "命中 / 总数", 24, MUTED, False, "right")
    label(1105, 393, "正确率", 24, MUTED, False, "right")

    def xrate(rate):
        return 438 + (rate-.40)*1590

    for n in (.40, .50, .60, .70):
        x = xrate(n)
        clr = RED if n == .70 else MUTED
        line(x, 427, x, 698, RED if n == .70 else GREY, 1.1, "--" if n == .70 else "-")
        label(x, 393, f"{n:.0%}", 23, clr, n == .70, "center")
    for i, (cal, lag) in enumerate([("Swap", 2), ("Swap", 5), ("Pulse", 2), ("Pulse", 5)]):
        y = 461+67*i
        row = data["primary", cal, lag]
        key = "加入价差" if cal == "Swap" else "冲量选时"
        label(76, y, key, 26, INK, True)
        label(252, y, f"+{lag}分", 23, MUTED, False, "right")
        label(382, y, f"{row['correct']} / {row['n']}", 24, INK, False, "right")
        a, b = xrate(row["accuracy"]), xrate(row["base"])
        line(a, y, b, y, MUTED, 2.5)
        dot(b, y, MUTED, 13)
        dot(a, y, TEAL, 9)
        label(1105, y, pct(row["accuracy"]), 32, TEAL, True, "right")
    line(76, 723, 1120, 723)
    dot(86, 771, TEAL)
    label(106, 771, "本次方法", 24)
    dot(280, 771, MUTED)
    label(301, 771, "同刻旧模型 X", 24)
    label(1105, 771, "同一批提醒按两档延迟分别计分", 23, MUTED, False, "right")

    tile(854, 314)
    label(76, 910, "02    送达延迟 5 分钟时，多空都没过线", 35, DARK, True)
    xs = (76, 406, 629, 845, 1105)
    for x, item in zip(xs, ("实验", "月均条数", "看多正确率", "看空正确率", "平均净变动¹"), strict=True):
        label(x, 982, item, 24, MUTED, False, "left" if x == 76 else "right")
    line(76, 1012, 1120, 1012)
    for i, (cal, title) in enumerate((("Swap", "原时点加价差"), ("Pulse", "冲量另选时"))):
        row = data["primary", cal, 5]
        values = (title, f"{row['per_month']:.2f}", pct(row["long"]), pct(row["short"]), f"{row['net7']:.2f} bp")
        for x, value in zip(xs, values, strict=True):
            label(x, 1051+i*62, value, 28, INK if x != 1105 else RED, True, "left" if x == 76 else "right")

    tile(1194, 349)
    label(76, 1249, "03    只看第一段涨跌，判断会更准吗？", 35, DARK, True)
    first = pd.read_csv(Path(__file__).parent/"pulse/precision/results/summary.csv")
    first = first.query("window=='primary' and minutes==5 and side=='all'").set_index("rule")
    label(76, 1312, "模拟 5 分钟送达，观察此后 30 分钟先涨 0.2% 还是先跌 0.2%。", 27)
    for i, (k, name) in enumerate([("USD", "原时点加价差"), ("Lead", "冲量另选时")]):
        y = 1370+i*52
        a = first.loc[k]
        label(76, y, name, 27, INK, True)
        label(520, y, f"判对 {int(a.first_ok)} / {int(a.hit)}", 26, INK, False, "right")
        label(780, y, pct(a.on_hit), 29, TEAL, True, "right")
        label(1105, y, f"另有 {int(a.none)} 条未触线", 25, MUTED, False, "right")
    line(76, 1464, 1120, 1464)
    label(76, 1503, "以全部提醒为分母，先触方向判对的占比分别为 "
          + pct(first.loc["USD", "on_all"])+" 和 "+pct(first.loc["Lead", "on_all"])+"。", 25, MUTED)
    label(64, 1590, "¹  首尾各计 7 bp 费用并计入资金费。1 bp = 0.01%。历史首笔成交仅用作计分参考。", 23, MUTED)
    label(64, 1638, "第一段看先触线的一侧，不要求 30 分钟后仍保持方向。未触线的提醒单列。", 23, MUTED)
    label(64, 1691, "公开数据  /  Binance、Bitstamp、Bitfinex      ·      主窗为已研究历史      ·      仅供模拟复核", 23, DARK, True)
    fig.savefig(path, dpi=DPI, metadata={"Software": "BTC Research"})
    plt.close(fig)
