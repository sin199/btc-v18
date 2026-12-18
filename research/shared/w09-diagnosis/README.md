# W09 · V19 误报、漏报及 V20 方向实验

[研究结论](report.md) · [Excel 可筛选复核](BTC-W09.xlsx) · [主预案](plan.md) · [追加时机检验](timing.md) · [逆势对照](continuation.md)

起点 6862ba9，主预案 1142eb9，代码和追加时机预案 de58950，回放及核验结果 3f686b2，逆势检验和工作簿 4728ac6。原 W08 不变。修正后的独立回放以 Clean 表示，不更换线上参数。各方法分市场。多为 1，空为 −1，观望为 0。汇总表 side=0 表示多空合计。UTC 统计日使用五分钟开盘所属日，提醒时间使用该根收盘，序号 0 为 2025-12-16 00:00 UTC 开盘。全部结果来自历史模拟，非用户记录。

## 数据和计算

- [全年归档](../../CHECKSUMS)含两所各 105,120 根，延伸段 [tail.csv](tail.csv) 为 2026-12-16 至 17 的公开合约、指数和标记五分钟行情。与 W06 已有 OHLCV 逐行核对。最近完整一年为 2025-12-18 至 2026-12-17，双所各 105,120 个基础输入，主动量币安全、OKX 缺 8 行。此前两天保留用于复现历史。采用 [W05](../w05-absorption/README.md) 和 [W06](../w06-regimes/README.md) 已核验的本所主动量，缺失不补。Index 和 Mark 均取本所相应序列。历史重放不能保证当时网络、交易所签收和数据修订时间。
- [grid.py](grid.py) 分段生成各折分数，按 W08 随机种子和路径计算，对齐原先校准期冷却后数目。无逐日数量要求。Archive 保留原版掩码，Fill 仅补原版测试时点，Clean 同时重建训练和校准。Price 前缀表示 V18 量价对照。Rolling 采用 Clean 的方向与分数，滚动门槛只依赖之前的分数。段内跨折冷却，各独立评估段首重置。prior 为 2026-03-21 至 09-16，main 为 09-17 至 12-15，tail 为 12-16 至 17。首 12 根不计事件，末 12 根不判断。
- [neighbor.py](neighbor.py) 使用当前量价、波动、基差、影线、扫荡，主动量不平衡与按价格反应缩放的成交不平衡统一滞后一根。候选为此前 60 日，最晚起点 i−13。按训练均方根缩放、裁剪后用平方欧氏距离，距离相同取较早。64 个邻居互相至少间隔 12 根。每个邻居只需其后至多 12 根的结果。提前标签是存在合规窗口，评估时仍严格一对一配对。没有将事后分组用作输入。
- [calls](results/calls.csv.gz) 中 score 和 cut 指触发机会的原分数与门槛，V20 如改向也保留此依据。其预测净值、提前频率与条件见 [predictions](results/predictions.csv)。没有提醒的情况保留在 [summary](results/summary.csv) 和 [events](results/events.csv.gz)。[segments](results/segments.csv) 按发信归入提醒数，按终点归入事件和命中。六根冷却后仍可能有一小时窗口重叠。后验重复异动分组只在 [audit](audit/) 输出，按发信后第 2 至 12 根收盘的一小时变化判断，末端截断按原 W08 保留。主段、较早段、最近两日不合并推断。七日块只缓解时间相关，不能消除历史多轮使用、极值影响或两所相关性。
- 空白表示无样本或不适用。工作簿基于已归档的结果，发信与事件明细选原版、重建、V18 量价重建、V20 和滚动门槛。各自复算会重复出现同一行情。完整版见压缩表。

## 从仓库根目录复现

Linux、Python 3.12、g++、GNU coreutils 和 [固定依赖](../../requirements.txt)。保持断言开启。不需要账户、密钥、浏览器或网络。输出采用新建的临时目录，避免覆盖已提交结果。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cd research/shared/w09-diagnosis
o=$(mktemp -d)
sha256sum --quiet -c INPUTS.sha256
sha256sum --quiet -c SHA256SUMS
python run09.py --output "$o/results"
python check09.py --input "$o/results" --output "$o/audit"
python follow.py --input "$o/results" --output "$o/follow"
for part in results audit follow; do diff -qr "$part" "$o/$part"; done
```

已使用独立目录重跑三步，输出全部逐字节一致。包含所有方法的 18,472 条提醒与 13,560 条事件行通过复核，行数含对照，不等同独立行情数量。校验包含时间截断、滞后成交量、邻居标签、滚动窗口、同向间隔、价差费用、提前边界、最大匹配和无提醒分母。不同 BLAS、压缩库和浮点平台可能引入字节差异，需对照实值和时点。

可选公开复取需 curl。工作簿另用 XlsxWriter 3.2.9 生成，使用 openpyxl 3.1.5 复核全部 3,890 行发信明细的方向、价格和收益。同版本两次生成字节一致。

```bash
python collect.py --output "$o/tail.csv"
cmp tail.csv "$o/tail.csv"
python check09.py --input "$o/results" --output "$o/online" --online
python workbook.py --output "$o/BTC-W09.xlsx"
cmp BTC-W09.xlsx "$o/BTC-W09.xlsx"
```

追加脚本只读公共行情。交易所历史档案若有修订，保留新旧差异，勿自动覆盖原始输入。本轮首次独立输出遇到 pandas 的 rolling 同名方法冲突，已改为显式列索引并完成重跑。
