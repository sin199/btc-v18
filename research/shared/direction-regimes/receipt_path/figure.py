"""Mobile-sized static chart from verified totals. Bands retain the intra-second range."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.font_manager import FontProperties
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from .schedule import HERE, check


def draw(path):
    score = pd.read_csv(HERE/"results/summary.csv").set_index(["window", "calendar", "minutes", "rule", "side"])
    joint = pd.read_csv(HERE/"sweep/stability.csv").set_index(["window", "calendar", "side"])
    bounds = pd.read_csv(HERE/"limits/clock_limits.csv").set_index("calendar")
    with np.load(HERE/"sweep/common.npz", allow_pickle=False) as z:
        data = z["counts"][0].sum(axis=2)
        check(list(z["calendars"]) == ["Wait", "Swap"] and list(z["policies"]) == ["X", "Guard"], "series order")
    def value(c, lag, rule):
        return score.loc[("primary", c, lag, rule, "all")]
    labels = {"Wait": "等下一条", "Swap": "突变先发"}
    w, h, dpi = 1200, 2040, 100
    fg, dim, main = "#142D3B", "#425B67", "#142F3D"
    cool, warm, cream, band, line = "#06665F", "#AD4429", "#FAFCFB", "#E6F1EE", "#C5D6D8"
    fig = Figure(figsize=(w/dpi, h/dpi), dpi=dpi, facecolor=cream)
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set(xlim=(0, w), ylim=(h, 0))
    ax.axis("off")
    fonts = [FontProperties(fname=f"/usr/share/fonts/opentype/noto/NotoSansCJK-{s}.ttc") for s in ("Regular", "Bold")]
    printed = []
    def text(x, y, string, size=30, ink=fg, bold=0, align="left"):
        printed.append(ax.text(x, y, string, ha=align, va="center", fontsize=0.72*size, color=ink,
                               fontproperties=fonts[bold], zorder=5))
    def box(x, y, a, b, color):
        ax.add_patch(Rectangle((x, y), a, b, facecolor=color, linewidth=0, zorder=0))
    def hr(y):
        ax.plot([55, 1145], [y, y], lw=1.4, color=line, zorder=1)
    box(0, 0, w, 263, main)
    text(54, 50, "BTCUSDT  永续      /      2023.12 – 2026.05      /      币安历史模拟", 27, "#B5E2DC", 1)
    text(52, 126, "提醒晚几分钟打开，方向还对吗？", 55, cream, 1)
    text(55, 209, "各 725 条。用收到后 30 分钟的涨跌判断方向对错。", 32, cream)
    text(55, 331, "01    同一条提醒，在两个时刻都对就稳了吗？", 37, fg, 1)
    for x, title in ((55, "原提醒"), (510, "两端都对"), (815, "中间失手"), (1140, "全程都对")):
        text(x, 405, title, 28, dim, 1, "left" if x == 55 else "right")
    hr(442)
    for i, (c, name) in enumerate(labels.items()):
        r = joint.loc["primary", c, "all"]
        y = 490+i*88
        text(55, y, name, 34, fg, 1)
        for x, field, color in ((510, "both", fg), (815, "caught_late", warm), (1140, "always", cool)):
            text(x, y, str(int(r[field])), 40, color, 1, "right")
        if i == 0:
            hr(y+44)
    text(55, 649, "两端为 2 分钟与 5 分钟。全程逐一检查每个可能的整数毫秒。", 28, dim)
    box(0, 710, w, 667, band)
    text(55, 770, "02    已走出 0.1% 就取消，保留下来的更准吗？", 37, fg, 1)
    text(55, 836, "沿预测方向涨跌超过或达到 0.1% 即取消，留出 15 秒传递时间。", 28, dim)
    for x, name in ((55, "延迟"), (348, "原准确率"), (565, "保留数"), (860, "保留后准确率"), (1140, "误删 / 取消")):
        text(x, 909, name, 26, dim, 1, "left" if x == 55 else "right")
    hr(943)
    for i, (c, lag) in enumerate((("Wait", 2), ("Wait", 5), ("Swap", 2), ("Swap", 5))):
        before, after = value(c, lag, "X"), value(c, lag, "Guard")
        y = 990+85*i
        text(55, y, ("等待" if c == "Wait" else "先发")+f" · {lag} 分", 29, fg)
        text(348, y, f"{before.accuracy:.2%}", 34, dim, 0, "right")
        text(565, y, str(int(after.issued)), 34, fg, 1, "right")
        text(860, y, f"{after.accuracy:.2%}", 36, dim if abs(after.accuracy-before.accuracy) < .00005 else (cool if after.accuracy > before.accuracy else warm), 1, "right")
        text(1140, y, f"{int(after.cancelled_right)} / {int(after.cancelled)}", 33, fg, 0, "right")
        if i < 3:
            hr(y+43)
    text(55, 1327, "月均 20 条需保留至少 600 条，其中至少判对 420 条才能达到七成。", 28, dim)
    text(55, 1443, "03    所有消息都延迟同样长的时间", 38, fg, 1)
    series = data[:, 0, 1]
    text(55, 1508, f"原提醒最多判对 {series[0].max()} 和 {series[1].max()} 条。浅色带为各秒内范围。", 28, dim)
    high = max(430, int(np.ceil((series.max()+5)/10))*10)
    low = int(np.floor((series.min()-5)/10))*10
    def yy(v):
        return 1814-221*(v-low)/(high-low)
    xs = np.linspace(144, 1133, 181)
    for yval in (low, high, 420):
        y = yy(yval)
        ax.plot([xs[0], xs[-1]], [y, y], lw=1.3 if yval != 420 else 2, color=warm if yval == 420 else line,
                ls="--" if yval == 420 else "-", zorder=1)
        text(119, y, str(yval), 25, warm if yval == 420 else dim, 1 if yval == 420 else 0, "right")
    for j, (c, name) in enumerate(labels.items()):
        color = (cool, "#4258A0")[j]
        y = series[j]
        check(int(y.max())+int(bounds.loc[c, "min_new_correct"]) >= 420, "coverage of chart")
        lower = np.minimum.reduceat(y, np.arange(0, 180001, 1000))
        upper = np.maximum.reduceat(y, np.arange(0, 180001, 1000))
        ax.fill_between(xs, yy(lower), yy(upper), alpha=.15, color=color, linewidth=0)
        ax.plot(xs, yy(y[::1000]), color=color, lw=2.1)
        xkey = 700+j*245
        ax.plot([xkey, xkey+43], [1446, 1446], color=color, lw=5)
        text(xkey+58, 1443, name, 27, color, 1)
    for i in range(4):
        text(xs[60*i], 1860, f"{2+i} 分", 27, dim, 0, "center")
    hr(1914)
    text(55, 1961, "方向命中不代表盈利。成交价取公开首笔，未测量真实送达或成交。", 27, dim)
    text(55, 2007, "两套方案有重叠，提醒数不能相加。历史已在其他研究使用。", 27, dim)
    canvas.draw()
    drawn = [obj.get_window_extent(canvas.get_renderer()) for obj in printed]
    for n, b in enumerate(drawn):
        check(b.xmin >= 0 and b.xmax <= w and b.ymin >= 0 and b.ymax <= h, ("text bounds", n))
        check(not any(b.overlaps(other) for other in drawn[:n]), ("label collision", n))
    check(not path.exists(), "new output")
    canvas.print_png(path)


if __name__ == "__main__":
    draw(Path(sys.argv[1]))
