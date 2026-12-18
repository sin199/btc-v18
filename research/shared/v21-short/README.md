# V21 第八轮 · 做空与资金费条件复核

[中文研究报告](report.md) · [中文逐笔复盘](results/review.csv) · [32 个趋势段](episodes.png) · [预定方案](plan.md) · [追加分析范围](diagnosis.md)

主检验未通过。保留历史研究结果，不改正式版或实盘设置。基于 491a2de，依次为事前方案 945cc7a、实现和独立复核程序 6c46ec3、主结果和补充分析范围 24ef1c3、趋势段拆解与报告数据 4c13c3e。数据截至 2026-12-15 UTC 全日，最后一笔到期边界为次日 00 时。没有实时 API 请求。

## 复算

在本目录运行，使用 Python 3.12.14、NumPy 2.3.5、pandas 2.2.3 和 GNU sha256sum。绘图另用 Matplotlib 3.10.8 与 Debian Noto Sans CJK 字体。保留 Python 断言。输出目录需为新路径。绘图库和字体版本不同可能使图像字节有差异。

```bash
set -eu
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c INPUTS.sha256
out=$(mktemp -d)
echo "$out"
python3 -B -W error -m unittest discover
python3 -B -W error replay8.py --output "$out/results"
python3 -B -W error audit8.py "$out/results/ledger.csv.gz"
python3 -B -W error score8.py "$out/results"
python3 -B -W error check_ci8.py "$out/results/ledger.csv.gz" "$out/results/intervals.csv"
python3 -B -W error review8.py "$out/results"
python3 -B -W error verify8.py "$out/results"
diff -rq results "$out/results"
MPLCONFIGDIR="$out/mpl" python3 -B -W error chart8.py "$out/results" "$out/episodes.png"
cmp episodes.png "$out/episodes.png"
```

19 项测试通过。完整重跑的表格、压缩账本和图片与提交版本逐字节相同。[模拟程序](replay8.py)校验上游输入哈希，重新计算全部时点两所趋势及费率状态，与第六轮逐列核对。原入选的两档入场与第七轮到期结果一致。[独立审计](audit8.py)不调用本轮的方向、入场、退出或估值代码，从历史行情重算逐笔结果。[独立区间核对](check_ci8.py)以日频次加权检查按日累计法。[汇总复核](verify8.py)检查 16 组对照、112 组变体和 390 行中文表。23 项条件成立，另有 4 项失败。所有条件须同时成立，无评分通过比例。

## 读取结果

- [逐笔账本](results/ledger.csv.gz) 的 period 为 early 或 main，venue 为币安 bn 或 Bybit by，t 是 UTC 决策毫秒时间戳，side 为多 1 空 −1。window 为 open（08、16 时）或 midnight（00 时），两者都只持至下一次八小时结算。episode 按完整时钟自趋势段开始，age 从 1 起。chosen 为入选，band 按平均 ADX14 的 35 和 45 两个边界分三档。入选和未入选都计 base 和 delay，只有入选才增加五种诊断。两所共 (1,593 + 492) × 2 × 2 + (287 + 26) × 2 × 5 = 11,470 行，包含 10,367 次可定价模拟、1,099 次跳过、4 行缺价，不能视为独立样本数。
- entry_signal、exit_signal、entry_i、exit_i 均从 T 所在五分钟线起按 0 编号。未用的信号记 −1。提前退出取 exit_i 开盘价，expiry 取第 95 根的收盘价。skip 没有开仓，收益为零，missing 缺测留空。收益均相对单笔初始名义金额，以基点计算。gross 为价格变化，net 已扣费滑，funded 再计入资金费，stress_funded 提高单边费用和滑点至 10、5 基点。资金费估价用[第六轮归档](../v21-consensus/data.md)的标记价或收盘替代值。未模拟深度、强平、交易所下单排队及真实延迟。
- [汇总](results/summary.csv) 的 net 特指入选组平均 funded，other 为未选均值，all_trend 为全体均值。adjusted 为按入选数量加权的[分层差额](results/strata.csv)，same_gap 改为按[趋势段](results/episodes.csv)分层。控制变量只覆盖年份、小时和 ADX 档，仍有残余差异。[区间](results/intervals.csv)与[逐项判断](results/decision.csv)依据事前方案，置信区间未校正跨轮筛选。
- [入场和退出对照](results/variants.csv) 的 event 按可定价信号总数计算，per_fill 只看成交。delta 等于已成交信号的变化 timing 加上放弃原交易的影响 skipped_effect。tail_fill 为最差 5% 成交均值，向上取整。drawdown 为固定名义额累计基点回撤。mean_entry_gain_bp 正数代表比原价更有利。空白的成交均值表示没有成交。
- [集中度](results/concentration.csv) 按段内是否已有入选分组，first、later 的对照同样只依据该时点之前的入选记录。ex1、ex2 在各自组内按段总净额剔除最佳一段、两段，剔除后无剩余笔数时留空。可联系[年度](results/years.csv)和[每段](results/runs.csv)复核。中文表覆盖主期主时段 195 个信号的两所模拟，净基点和价格展示至小数点后四位。
