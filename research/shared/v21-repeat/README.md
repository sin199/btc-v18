# V21 第九轮 · 趋势中的重复入场

[中文报告](report.md) · [两种时钟与第二笔对照图](comparison.png) · [372 行中文逐笔表](results/review.csv) · [预定方案](plan.md) · [追加诊断范围](diagnosis.md)

结论为未通过，保持离线研究。起点 4676d20。方案 2a186d1，程序 7cfc113，主结果 7b16c70，保留并发更新 f91000e，时间拆解与复核 a1918ec。源数据沿用第六轮 BTCUSDT 归档，未使用封存的前瞻数据。

## 离线复算

在本目录运行。使用 Python 3.12、NumPy、pandas、GNU sha256sum。绘图另需 Matplotlib 和 Debian Noto Sans CJK 字体。保留断言，输出到新路径。字体和绘图库版本变化可能导致图片的二进制差异。

```bash
set -eu
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c INPUTS.sha256
out=$(mktemp -d)
echo "$out"
export OPENBLAS_NUM_THREADS=1
python3 -B -W error -m unittest discover
python3 -B -W error replay9.py --output "$out/results"
python3 -B -W error audit9.py "$out/results"
python3 -B -W error score9.py "$out/results"
python3 -B -W error check_ci9.py "$out/results"
python3 -B -W error review9.py "$out/results"
python3 -B -W error verify9.py "$out/results"
diff -rq results "$out/results"
MPLCONFIGDIR="$out/mpl" python3 -B -W error chart9.py "$out/results" "$out/comparison.png"
cmp comparison.png "$out/comparison.png"
```

19 项测试通过。复算后表格、账本和图与本目录归档逐字节一致。审计输出的 5 项策略条件失败指三项主指标的区间下界及两所晚时钟配对差未过零。执行校验出错时脚本会抛出异常。

## 文件与定义

- [决策表](results/grid.csv.gz) 有 14,332 行，包含中性。period 为主期 main 或早期 early，shift 为相对原八小时时钟的平移小时数。t 为 UTC 决策毫秒时间戳。window 为 open（原 08、16，晚 12、20）或 midnight（原 00，晚 04）。episode 是趋势段起点，age 为连续时点数，prior 为同段同窗口在 T 前的入选数。vol 为两所一小时 ATR14 除以本所收盘的平均比率。phase 中 break 为双所突破，follow 为两所收盘顺向但未同时突破，pullback 包含回撤和分歧，无法据此判断真反转。
- [回放账本](results/ledger.csv.gz) 中每个共同趋势时点的两个交易所各有五种情景。bn 为币安，by 为 Bybit。side 为 1 多、−1 空。entry_i、exit_i 从 T 开始按五分钟线编号。提前退出用第 49 根开盘，到期取第 95 根收盘。gross 为毛基点，net 扣交易费和滑点，funded 加入资金费，stress_funded 采用较高成本。原时钟提前退出不计结算，晚时钟提前退出仍计结算。估价采用[第六轮](../v21-consensus/data.md)的标记价或收盘近似值。未模拟真实深度、排队、强平或标记价触发。
- 41,830 行含 41,819 行可定价模拟、11 行缺测。币安 2023-11-10 两个原时钟时点各五行，Bybit 2020-10-10 20 时延迟一行。缺测全部是此前未入选过的非入选多头，不计为零。每个时钟只保留本期内完整可观察的交易窗口。
- [匹配明细](results/pairs.csv) 在执行模拟之前固定，不读取收益。权重在同一目标内和为 1。相同决定时点在两所使用同一匹配。对照可复用，跨年份、同小时、不同趋势段。全部 831 个配对只作事后估值。[逐目标差额](results/comparisons.csv) 逐所列出可匹配的目标和加权对照均值。汇总中的有效对照数等于各对照累计权重之和的平方除以各自累计权重平方之和。
- [汇总](results/summary.csv) 的 net 为含资金费、扣成本后的再次入选均值。target 与 control 只看可配对样本。ex_two 按本组段内累计净收益剔除最高两段后再计算每笔均值。分母为零时留空。[分组](results/groups.csv) 的 first、second、third_plus 互斥，repeat 包含后两项。[退出对照](results/variants.csv) 中 delta 为与基准配对的变化，按原交易盈亏拆分为 benefit_losses 和 effect_winners，worst5 为最差 5% 成交的均值，向上取整。
- [时间拆解](results/clock_effect.csv) A 为原时钟，B 仅延后执行原名单，C 重新选择晚时钟名单。[B 的逐笔定价](results/shifted_orders.csv) 按原信号 t 索引，另给实际模拟入场时间 executed_at。中文复盘表包含主期两时钟、两所、所有入选空单，价格和净基点四舍五入至四位小数。首笔或无匹配时对照和配对差留空。

## 交叉检查

回放验证上游文件哈希，原时钟基准和延迟 8,340 行与第八轮核对。[独立逐笔重算](audit9.py) 从源行情聚合趋势、费率和 ATR，枚举可比交易并用展开的现金流公式核算。[独立区间程序](check_ci9.py) 逐轮对趋势段计数，校验向量化抽样的点估计、有效轮数和上下界。[汇总核验](verify9.py) 重算 32 组汇总、160 组变体和中文表的主要金额。
