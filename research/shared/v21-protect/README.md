# V21 第七轮 · 双所同向入场的退出对照

[中文报告](report.md) · [中文逐笔表](results/review.csv) · [极端案例](examples.png) · [事前方案](plan.md) · [事后诊断范围](follow.md)

两倍小时 ATR 固定止损未通过检验。其他七个提前退出对照在主段两所也均为负。保持研究状态，不修改实盘或发布信号。

基于 c9b1cdb。方案 c6ac6c2，回放、统计和独立审计 ca54eeb，主结果和追加诊断范围 4c4d23d，中文表、案例与复核 59e336f。所有路径从本目录出发。仓库原有各轮结果无需修改。

## 离线复算

使用 Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、GNU sha256sum。保留断言并使用新输出目录。脚本校验第六轮及其上游输入校验清单。绘图另需 Matplotlib 3.10.8 和 Debian Noto Sans CJK 字体，字体库或绘图库版本变化可能造成 PNG 字节差异。

```bash
set -eu
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c INPUTS.sha256
out=$(mktemp -d)
echo "$out"
python3 -B -W error -m unittest discover
python3 -B -W error replay7.py --output "$out/results"
python3 -B -W error audit7.py "$out/results/trades.csv.gz"
python3 -B -W error score7.py "$out/results"
python3 -B -W error check_ci7.py "$out/results/trades.csv.gz" "$out/results/intervals.csv"
python3 -B -W error review7.py "$out/results"
python3 -B -W error verify7.py "$out/results"
diff -rq results "$out/results"
MPLCONFIGDIR="$out/mpl" python3 -B -W error examples7.py "$out/results" "$out/examples.png"
cmp examples.png "$out/examples.png"
```

20 组测试通过。账本为 (195 + 18) × 2 个市场 × 2 种延迟 × 9 条规则，共 7,668 行、7,899 笔退出成交。完整重跑的结果目录和图与提交文件逐字节一致。核验程序输出的 False 表示候选未通过策略条件。核验本身失败会抛出错误。

## 结果怎么读

- [trades.csv.gz](results/trades.csv.gz) 每行一条模拟，键为 period、venue、t、delay、rule。main 与 early 分开，bn 为币安，by 为 Bybit。t 为 UTC 信号时间的毫秒时间戳，delay 为分钟。side 为 +1 多或 −1 空。atr、dist 和所有价格单位为 USDT。ADX 和 ATR 在 T 前刚完成的 K 线上计算。follow 仅为诊断。
- first_i 和 last_i 为从实际入场所在五分钟线算起的零基序号。first_qty 为首次退出比例。单腿时首尾记录相同。half 表示执行减仓，expiry 为到期，stop 为触线，gap 按跳空开盘退出。成交价未调整费滑。gross 为毛基点，net 含费滑未含资金费，funded 为含资金费净基点，stress_funded 提高两侧成本，adverse_funded 仅加重止损成交滑点。mark_source 是潜在结算点的估值来源。主段每所 195 个点中，币安 118 个有报告标记价，77 个用合约收盘价近似，Bybit 全部用合约收盘价近似。
- [summary.csv](results/summary.csv) 的 drawdown_bp 是逐笔固定名义金额的累计净基点相对历史最高点的最大跌幅，包含零起点。stop_count 包含 gap。大亏计入恰好 −100 基点。tail_bp 为各规则自身最差 5% 均值。
- [attribution.csv](results/attribution.csv) 中规则减去 reference。winners_bp 和 losers_bp 按对照盈利、亏损分别累计变化并除以同组全体笔数。small_losses_bp 和 large_losses_bp 拆解后者。cost_effect_bp 为费用变化对净收益的贡献，正值表示成本减少。top3_effect_bp 固定对照最优三笔的名单，区别于各规则单独去掉自己最优三笔。
- [subgroups.csv](results/subgroups.csv) 每个 axis 单独分组，mean_bp 分母为组内成交数，contribution_bp 将组外记零且分母为全体信号数。不同分组维度不能相加。区间见 [intervals.csv](results/intervals.csv)，判断见 [decision.csv](results/decision.csv)。[方向分年](results/directions.csv)、[首五分钟分歧](results/agreement.csv)和[互换信号来源](results/swap.csv)属追加诊断。

## 交叉核验

回放核对原到期基准、两种入场延迟、趋势强度、[三档固定距离触线数](../v21-risk-notes/results/touches.csv)及原本到期盈利数。[独立成交核对](audit7.py)从第六轮存档重新按小时聚合行情，使用滞后一根的止损线数组找首次触线，按展开的现金流公式复算各腿。[独立区间核对](check_ci7.py)按重复日期的频数加权，处理尾部边界处的重复交易。两种方法使用相同的底层行情和随机种子，不提供新样本。[汇总核验](verify7.py)核对 72 行汇总、96 项配对变化、分层加总和 390 行中文记录。
