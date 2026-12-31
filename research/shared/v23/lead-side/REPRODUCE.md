# LC02 复算与交接

分支 research/v23-side-15ab736 从 [15ab736](https://github.com/sin199/btc-v18/commit/15ab73640583c2fb07ff0f6573471cb4947e373b) 继续，仅在 research/shared/v23/lead-side 下新增文件。保留相邻 lead-clock 和 receipt-flow。预案 65eb2b8，训练代码 15fec26 与[断言修复](IMPLEMENTATION.md) e22297b，预先冻结分数 35814d8，计分代码 5e61eec，结果 f8f417c，复核 f7a0f76，计分后算术上界与工作簿 20853c5。

## 准备行情

用 Python 3.12.14，依赖见 [fa1e36b 公共资料](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes) 的 margin_clock/requirements.txt。将此版本的 research/shared/direction-regimes 绝对路径赋给 ARC。使用其中的 index_gap/rank-market/first.npz、onset_clock/settlements.csv 和 premium/market/waves.csv.gz。按 [RF01 取数说明](../receipt-flow/REPRODUCE.md) 从公开归档生成 BARS。已有复核过的 perp.npy、spot.npy、settlements.csv 时直接给 BARS 赋绝对路径。主程序和独立程序均检查文件指纹。本轮复用了上述行情文件，没有重新下载全部行情或重新训练 G2、C1 和 V。

在本目录执行下列命令。第三个参数必须是尚不存在的输出目录。

~~~bash
work=$(mktemp -d)
bash replay.sh "$BARS" "$ARC" "$work/replay"
~~~

[脚本](replay.sh)检查文件散列和六个单元测试，重训后按字节比较所有 CSV，独立核验十张表，复算上界，并且用 openpyxl 回读中文工作簿逐个单元格核对。固定环境以外的浮点运算可能影响 CSV 文本。单独复核已提交结果可运行以下命令，分数、金额与其余连续数值的绝对误差限为 1e−10，区间为 1e−12，方向和条数完全相等。

~~~bash
dest=$(mktemp -d)
OPENBLAS_NUM_THREADS=1 python -B verify.py "$BARS" "$ARC" out "$dest/checks.json"
diff checks.json "$dest/checks.json"
~~~

## 核验范围

- [训练](fit.py)按[预案](PLAN.md)从现货和永续 241 分钟历史构造过去窗口。两者都完整的时点才参与训练，P 与 X 使用相同样本。每块训练 102,854–103,266 个时点，标签可重叠。最后训练决策距检验块开始至少七天，最后标签距检验起点仍超过六天二十三小时。相邻检验按三个月向前滚动。历史检验结果成熟后才可能用于之后的训练。
- [系数](out/coefficients.csv)用从零开始的列序。按 5、15、60、240 分钟，每窗依次 r、p、F 和前三窗的 F 乘对数相对量。前 15 列是永续，后 15 列为现货，最后 12 列依次为各窗口的三种分歧。除以 scale 再乘 w2 和 w5。两档分数相加非负判多。分数无概率解释。
- [计分](score.py)的 t 为 UTC 收盘毫秒，lag 为计划延迟分钟，entry、exit 用美分，entry_ms、exit_ms 为相对计划分钟的首笔毫秒偏移。触线窗口从收到的目标分钟开始，取第 0 至 29 分钟。first 为首次触线分钟，−1 未触，−2 缺失。第 5 分钟首笔偏移不早于入场首笔时可确认足 300 秒，更早且开价已触线时算过早，否则不确定。joint 为双档均严格，upper 只放宽此边界。资金费正数代表支付，按实际两笔时间左开右闭。汇总表 side 为提醒方向，波段表为行情方向，changed 表 old_side 为 G 原方向，0 均为合计。
- [独立核验](verify.py)以原始坐标下等价的对角惩罚回归重算 16 组双档拟合、456 行尺度与系数、2,456 个分数和 1,228 个方向。由美分整数价格与 Decimal 资金费重算 9,824 条路径，基础时点含 49 次第 5 分钟首触。枚举全部波段的分钟归属，逐日重建 10,000 次重抽的日期和 12 项区间。[结果](checks.json)
- [上界脚本](limits.py)分别从每个方法是否命中，以及全体同向时的错误与平价反算上界，未将其用于选样、训练或宣称可交易。

本轮已从提交 20853c5 对应工作树在全新输出目录执行完整离线流程，六项测试、全部结果比较、独立复核、上界及工作簿单元格核对均通过。
