# W03 复算和交接

[报告](report.md) · [主预案](plan.md) · [补充预案](followup.md) · [全部结果](results/) · [追加对照](controls/)

固定 Neutral 的原提醒时点，分别检验未来异动终点、入场后空间和方向。维持多、空、观望三种输出，不预设每日条数。主预案中的概率预测检验通过，预警保留和方向交易条件未通过。所有代码仅用于本地回放。

## 离线复算

在研究分支仓库根目录使用 Linux、Python 3.12、GNU coreutils 和支持 C++17 与 OpenMP 的 g++。依赖见 [research/requirements.txt](../../requirements.txt)，可先运行 `python -m pip install -r research/requirements.txt`。下面步骤不访问网络，不加 `-O`，自动使用新的临时目录。

```bash
set -eu
w=research/shared/w03-abstain
out=$(mktemp -d)
(cd "$w" && for f in INPUTS.sha256 SHA256SUMS CONTROLS.sha256; do sha256sum -c "$f"; done)
python "$w/replay.py" --output "$out/results"
python "$w/controls.py" "$out/results" --output "$out/controls"
python "$w/audit.py" "$out/results"
diff -rq "$w/results" "$out/results"
diff -rq "$w/controls" "$out/controls"
```

同一环境中三次完整重放、三次追加对照分别逐字节一致。跨平台二进制库和压缩格式可能产生末位差异。主程序检查 V18、W01、原资金费等上游清单。若后续研究更新了旧依赖，可在本报告提交对应的独立工作树运行。

可选复采只访问公开市场数据。两所 12 月 17 日五分钟线分别与一分钟聚合核验，取三次实际结算。两次下载保存的输入相同。接口可能修订历史或缩短保留期，以[已冻结输入](inputs/)重放为准，差异应另存。

```bash
w=research/shared/w03-abstain
tmp=$(mktemp -d)
python "$w/collect.py" --output "$tmp/check"
diff -rq "$w/inputs" "$tmp/check"
```

## 边界与重放

- [数据及基线](baseline.py) 使用 2025-12-16 起的一年归档、W01 的 12 月 16 日和本轮 12 月 17 日。i 是五分钟开盘行号，决策发生在 1765843200000 + (i + 1) × 300000 毫秒。main 为第 275–364 日，earlier 为第 95–274 日，extra 为第 366 日。三组分别计分，不合并。新增日的模型从第 365 日生效，12 月 16 日仅用于让冷却和特征延续，结果表按 366 分组。
- 主段完全沿用 V18 冻结路径分和可用行，核对 W01，未叠加 W02 的持仓缺测。每所 25,908 个可到期时点，币安有 594 行不可用。早期两所各 51,828 个时点，使用完整五分钟行情，重建以本所历史为库的 Neutral。新增日使用封存网站模型中既有的路径库，无须运行网站。仅在临时目录编译原版路径函数，并行处理彼此独立的行。
- [模型](forecast.py) 每段 17,268 个已到期训练时点。特征只用本所 OHLCV。查询时刻 i 预测未来 i+j 的一小时事件，比较基价是 i+j−12 的收盘，j 从 2 到 12，所有基价在发信时已知。最后一个恒定的零基价差移除。所用 20 个交易所与训练段组合均有校准提醒。每段过滤门槛只从本段过去 30 日已满足基线冷却的校准提醒中计算，末 12 根隔离。观察期直接保留或拦截原提醒，不重新排队。
- [回放](replay.py) 先生成预测和三态决策，再读取事后价格。每条真实提醒延迟 5 分钟取 i+2 开盘，在 i+12 收盘退出。费和滑点按进出两侧成交金额计算。资金费结算按开仓后、退出时及之前的名义八小时时刻，币安用结算记录标记价，OKX 用结算前一根标记收盘。较早 OKX 有 534 个缺费率结算点。未跨缺失结算的原提醒有 581/668 条，其他 87 条的含资金费列留空，主成本结果仍保留。末 90 日没有该缺口。
- [独立核对](audit.py) 用原始价差重建事件与配对，检查入场后每个标签、全部门槛与冷却的执行、资金费和压力结果。对早期及新增日的路径库逐段抽查校准与测试期首尾、两个方向最高分时点。相同数量随机保留的命中期望用超几何组合数重算。按原提醒日重建主区间。每所选第 95、335、365 日开始的三段，固定原提醒，扰动中点附近之后的价格和量，复查此前特征与已有候选预测，含新增日模型的校准行。重用相同拟合求解器，无法证明实时数据延迟或历史修订不存在。
- 复核覆盖 156,024 个决策行、19,348 条各模型提醒记录、11,180 行模型与事件组合和 2,160 行成本压力统计。各方法在同一历史重复评估，行数不代表独立交易数量。

## 输出索引

| 文件 | 读法 |
|---|---|
| [paths](results/paths.csv.gz) · [folds](results/folds.csv) | 早期及新增日路径计数，主段读取原 ref/scores.csv。高侧计数除 2,048 为 Neutral 分。分段表保留训练边界、样本和各自门槛 |
| [candidates](results/candidates.csv.gz) · [decisions](results/decisions.csv.gz) | 前者记录冷却后原始提醒，cal 为校准，warm 为预热，各段可以重复计算同一历史时点。后者每个测试时点一行，ready 假留空。1 多、−1 空、0 观望。p_ 为预测概率，mu_ 为预测净 bp，L/S 对应多空 |
| [scored](results/scored.csv.gz) · [forecasts](results/forecasts.csv) | 事后标签与概率评价，不能用于发信。event 为未来任意方向事件终点，room 为入场后任意方向至少 50 bp，race 为有利 50 bp 先到，不利 25 bp 曾触及记为 risk，win 为到期净值大于零。seg=0 代表窗口总计 |
| [alerts](results/alerts.csv.gz) · [events](results/events.csv.gz) · [gate](results/gate.csv) | 每条提醒、逐事件匹配、拦截与保留时的原标签。e 为事件终点，first 为首次同向 0.25% 收盘，hit 为普通命中，early 为额外留出十分钟。gate 的 original_hits 仅用于追踪被筛掉的原提醒。策略命中以重新配对为准 |
| [summary](results/summary.csv) · [periods](results/periods.csv) · [regimes](results/regimes.csv) · [stress](results/stress.csv) | 按方向、分段、状态和成本拆分。方向正确从收盘算，delayed_accuracy 从延迟入场算。n_funded 为含资金费的有效数，per_original_bp 按全部原时点分摊，观望为零。状态按提醒时刻分组，非事件分母 |
| [changes](results/changes.csv) · [tests](results/tests.csv) | 改变方向的方法没有随机过滤参照。增减命中按事件终点配对。主检验 improvement、alerts、positive 分别为概率增量、保留预警和主成本均值为正 |
| [追加对照](controls/summary.csv) · [预测](controls/predictions.csv.gz) | 追加模型只用于比较概率，不生成交易。与 [controls.py](controls.py) 一同保留。区间为事后诊断，不能代替预设检验 |

## 交接记录

主方案 d3de281，新增日数据 2e4db3b，模型与回放 6ba6bac，结果 0b19174，追加预案 9a1d002，复核及对照 a773748，追加结果 3a002f6。共享分支同时保留团队的 [A03 工作](../a03-liquidity/report.md)。下一轮建议独立评估原提醒之外的机会，新增提醒需单列对总误报的影响，保持本次结果冻结。
