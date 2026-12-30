"""Static mobile evidence card. No network or account connection."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

from fontTools.ttLib import TTFont
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle

from .evidence import build, verify

WIDTH, HEIGHT, DPI = 1200, 1740, 120
PAPER, INK, MID = "#F9F8F3", "#122E39", "#465F67"
AQUA, TEAL, RUST = "#A9EBDB", "#007565", "#A84629"
TINT, BORDER, WHITE = "#E8EFEC", "#CCD9D6", "#FFFFFF"


def draw(bundle, file, fonts):
    screen = plt.figure(figsize=(WIDTH/DPI, HEIGHT/DPI), dpi=DPI, facecolor=PAPER)
    ax = screen.add_axes([0, 0, 1, 1], xlim=(0, WIDTH), ylim=(HEIGHT, 0))
    ax.axis("off")
    labels = []

    def text(x, y, s, size=30, color=INK, bold=False, align="left"):
        font = FontProperties(fname=fonts[int(bold)], size=size*72/DPI)
        obj = ax.text(x, y, str(s), ha=align, va="center", color=color,
                      fontproperties=font, zorder=5, linespacing=1.3)
        labels.append(obj)

    def rect(x, y, w, h, color):
        ax.add_patch(Rectangle((x, y), w, h, linewidth=0, facecolor=color))

    def line(y):
        rect(60, y, 1080, 2, BORDER)

    main = bundle["exact"].loc["primary", 5, "all"]
    start = bundle["exact"].loc["primary", 2, "all"]
    a, b, c = int(main.first_right), int(main.enrolled-main.first_right), int(main.no_hit)
    n = a+b+c
    stats = bundle["original"]
    control = stats.loc["primary", 5, "Base", "all"]
    signal = stats.loc["primary", 5, "First", "all"]
    lim = bundle["limits"].query("window=='primary' and rule=='First'").set_index("metric")
    monthly = bundle["monthly"].query("window == 'primary' and minutes == 5")
    freq = len(monthly)
    goal = freq*20
    lag = bundle["latency"].query("window == 'primary' and minutes == 5 and lag_input == 1").iloc[0]

    rect(0, 0, WIDTH, 325, INK)
    rect(60, 53, 13, 26, AQUA)
    text(89, 65, "QF01    /    币安 BTCUSDT 永续", 29, AQUA, True)
    text(1140, 65, "2023.12 — 2026.05   ·   30 个月", 27, WHITE, False, "right")
    text(60, 157, "季度合约成交能提前判对方向吗？", 63, WHITE, True)
    text(60, 247, f"月均 {n/freq:.2f} 次提醒，送达后首次触线的方向正确率为 {main.first_rate:.2%}。", 34, WHITE)
    text(60, 395, f"模拟 5 分钟送达，{n} 次提醒发生了什么", 43, INK, True)
    text(60, 463, "从收到时的永续首笔价格起，观察 30 分钟内先涨还是先跌 0.20%。", 29, MID)
    x = 60.
    for value, name, background, fg in [(a, "方向对", TEAL, WHITE), (b, "方向错", RUST, WHITE),
                                        (c, "未触线", "#D8E2DF", INK)]:
        width = 1080*value/n
        rect(x, 517, width-3, 119, background)
        text(x+width/2, 574, f"{value}  {name}", 38, fg, True, "center")
        x += width
    text(60, 705, f"有方向可判   {a} / {a+b}  =  {a/(a+b):.2%}", 33, TEAL, True)
    text(1140, 705, f"全部提醒   {a} / {n}  =  {a/n:.2%}", 33, INK, True, "right")
    text(60, 769, f"改为 2 分钟送达，判对 {int(start.first_right)} / {int(start.enrolled)}，正确率 {start.first_rate:.2%}。", 30, MID)
    line(821)
    text(60, 890, "若只删提醒，最多还能留多少？", 44, INK, True)
    text(60, 956, "多、空在两档送达时间都要达到 70%。下图假设事后已知所有答案。", 29, MID)
    left, width = 330, 681
    target_x = left+width*goal/n
    text(target_x, 1031, f"目标 {goal} 条", 27, RUST, True, "center")
    for i, (label, value, color) in enumerate([("原始提醒", n, MID),
                                               ("只要求首触", int(lim.loc["first", "ceiling"]), TEAL),
                                               ("首触和末价", int(lim.loc["joint", "ceiling"]), TEAL)]):
        y = 1093+i*90
        text(60, y, label, 34, INK, True)
        rect(left, y-18, width, 36, TINT)
        rect(left, y-18, width*value/n, 36, color)
        text(1140, y, str(value), 38, color, True, "right")
    ax.plot([target_x, target_x], [1057, 1310], color=RUST, lw=2, ls=(0, (4, 3)), zorder=3)
    text(60, 1368, "上限含未触线提醒。实际发送时无法提前知道该删哪些。", 29, MID)
    line(1421)
    text(60, 1487, f"半小时末价判对 {int(signal.end_ok)} 次，只用永续判向的对照为 {int(control.end_ok)} 次。", 32, INK, True)
    text(60, 1554, f"两份季度数据都少最后 1 分钟时，同向通过的提醒降至月均 {lag.monthly:.2f} 次。", 29, MID)
    rect(0, 1622, WIDTH, HEIGHT-1622, INK)
    text(60, 1679, "历史模拟    /    未达到目标", 32, AQUA, True)
    text(1140, 1679, "按 UTC 决策月统计    ·    无实盘成交", 26, WHITE, False, "right")
    screen.canvas.draw()
    renderer = screen.canvas.get_renderer()
    for item in labels:
        box = item.get_window_extent(renderer)
        verify(box.x0 >= 26 and box.x1 <= WIDTH-26 and box.y0 > 0 and box.y1 < HEIGHT, item.get_text())
    with file.open("xb") as out:
        screen.savefig(out, format="png", dpi=DPI, facecolor=PAPER, metadata={"Software": "QF01"})
    plt.close(screen)


def render(bundle, path):
    with TemporaryDirectory() as folder:
        fonts = []
        for w in ("Regular", "Bold"):
            src = Path("/usr/share/fonts/opentype/noto")/f"NotoSansCJK-{w}.ttc"
            font = TTFont(src, fontNumber=2, recalcTimestamp=False)
            local = Path(folder)/(w+".otf")
            font.save(local)
            font.close()
            fonts.append(local)
        draw(bundle, path, fonts)


if __name__ == "__main__":
    render(build(), Path(sys.argv[1]))
