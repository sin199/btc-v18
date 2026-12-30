"""Static explanatory figure generated exclusively from locked results."""
from pathlib import Path
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

from .common import HERE, ensure, verify
from .portable import table

NAVY, MUTED, GREEN, BRICK, PALE = "#142F40", "#476273", "#006E63", "#A34E31", "#D0DCE3"


def run(out):
    verify("LOCK", "RESULT")
    data = HERE/"results"
    rows = table(data/"summary.csv")
    briefs = table(data/"paired.csv")
    cjk = Path("/usr/share/fonts/opentype/noto")
    reg = FontProperties(fname=cjk/"NotoSansCJK-Regular.ttc")
    bold = FontProperties(fname=cjk/"NotoSansCJK-Bold.ttc")
    ensure(not out.exists(), "new location")
    fig = plt.figure(figsize=(9, 10), dpi=160, facecolor="#FCFDFD")
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, 1000)
    ax.set_ylim(1100, 0)
    ax.set_axis_off()

    def label(x, y, text, size=14, color=NAVY, strong=False, pos="left"):
        ax.text(x, y, text, fontsize=size, fontproperties=bold if strong else reg, va="center", ha=pos, color=color)

    def rule(y):
        ax.plot([54, 946], [y, y], color="#D1DDE3", linewidth=1)
    def one(lag, method="Flow", side="all"):
        return next(r for r in rows if r["clock"] == "P" and r["window"] == "primary" and
                    r["method"] == method and r["side"] == side and int(r["minutes"]) == lag)

    label(54, 50, "OF01    /    BTCUSDT 永续    •    2025.06 – 2026.05    •    历史模拟", 12, GREEN, True)
    label(54, 112, "收到提醒后，哪一边先走出 0.2%？", 24, NAVY, True)
    label(54, 164, "同一批永续提醒，分别模拟发出后 2 分钟和 5 分钟收到。", 14, MUTED)
    rule(204)
    label(54, 249, "加入期权成交后的全部提醒", 17, NAVY, True)
    for x, text, color in ((565, "判对", GREEN), (701, "反向", BRICK), (837, "未触线", PALE)):
        ax.barh(249, 20, height=20, left=x, color=color)
        label(x+29, 249, text, 12, MUTED)
    for lag, y in [(2, 318), (5, 399)]:
        row = one(lag)
        n = int(row["sent"])
        label(54, y, f"{lag} 分钟", 14, NAVY, True)
        left = 176
        for key, col in (("first_right", GREEN), ("first_wrong", BRICK), ("no_touch", PALE)):
            count = int(row[key])
            w = 770*count/n
            ax.barh(y, w, left=left, height=54, color=col)
            label(left+w/2, y-1, str(count), 16, NAVY if col == PALE else "white", True, "center")
            left += w
    label(54, 467, "首触准确率只看触线的提醒。全提醒命中率把未触线也留在分母内。", 12, MUTED)
    rule(508)
    label(54, 557, "首触方向准确率", 17, NAVY, True)
    label(727, 557, "2 分钟", 13, MUTED, True, "right")
    label(946, 557, "5 分钟", 13, MUTED, True, "right")
    specs = (("Flow", "all", "加入期权成交"), ("Control", "all", "同一模型去掉期权净量"),
             ("Base", "all", "原永续方向"), ("Flow", "long", "加入期权后  ·  看多"),
             ("Flow", "short", "加入期权后  ·  看空"))
    for i, (name, side, title) in enumerate(specs):
        y = 617+i*55
        label(54, y, title, 14, GREEN if i == 0 else NAVY, i == 0)
        for lag, x in [(2, 727), (5, 946)]:
            m = one(lag, name, side)
            label(x, y, f"{100*float(m['first_rate']):.1f}%", 16, GREEN if i == 0 else NAVY, i == 0, "right")
    rule(881)
    label(54, 925, "相对去掉期权净量的对照", 16, NAVY, True)
    for lag, x in [(2, 54), (5, 515)]:
        r = next(r for r in briefs if r["window"] == "primary" and r["clock"] == "P" and r["subset"] == "all"
                 and r["control"] == "Control" and r["measure"] == "first" and int(r["minutes"]) == lag)
        label(x, 979, f"{lag} 分钟    改对 {r['corrected']} 条    改错 {r['broken']} 条", 14, MUTED)
    label(54, 1050, "观察期为模拟收到后 30 分钟。两档重复使用相同提醒，数量不可相加。", 12, MUTED)
    fig.savefig(out, dpi=160, metadata={"Software": "BTC Research / OF01"})
    plt.close(fig)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
