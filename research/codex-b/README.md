# BTC 永续 · Codex B 首轮独立研究

[冻结方案](plan.md) · [研究报告](report.md) · [结果总表](results/summary.csv) · [分支内独立复核](verify.py)

## 复算

在仓库根目录运行。参考结果用 Linux、Python 3.12 和仓库现有固定版本依赖生成。执行复算无需网络、交易账户和运行时凭据。

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r research/requirements.txt
(cd research && sha256sum -c CHECKSUMS)
(cd research/codex-b && sha256sum -c SHA256SUMS)
python research/codex-b/run.py --output /path/to/independent-results
python research/codex-b/verify.py --output /path/to/independent-results
diff -rq research/codex-b/results /path/to/independent-results
```

将 `/path/to/independent-results` 换为自建的输出目录。跨平台浮点数尾数可能略有差异。冻结提交为 `7c13ec0`，上游快照为 `9c66443`。补充数据抓取命令为 `python research/codex-b/fetch.py /path/to/new-data-check`。OKX 的资金费率接口会随时间滚动删除早期记录，复算请用提交中的冻结副本。

## 数据出处

| 输入 | 覆盖与处理 |
| --- | --- |
| 两所 5 分钟行情、指数和标记价 | 上游 `binance.bin` 与 `okx.bin` 各 105,120 根完整 UTC K 线。两所各经 13 个日期 × 3 根公开 API 回查，复核 OHLC、BTC 量与 USDT 成交额 |
| 币安主动成交、持仓、盘口 | 上游 `minute.npz`、`micro.csv`、`depth.csv` 及 `depth-sources.csv`。分钟展开量复核至 5 分钟总量与主动买量。币安高频 OI、账户多空比和大户比统一滞后两根。盘口要求早晚段采样在各自窗口内，并统一滞后一根 |
| OKX 主动成交 | 上游 `okx-minute.npz`、`sources.csv`，从零基第 184 日起。使用原仓校验核对逐笔 ID、OHLC、BTC 数量和逐根连续输入 |
| OKX 日频持仓 | `/api/v5/rubik/stat/contracts/open-interest-history`，`BTC-USDT-SWAP`，`period=1D`，用 BTC 数量。两所日频 OI 均加一日和一根的可见性滞后 |
| 已结算资金费率 | 币安 `/fapi/v1/fundingRate`，OKX `/api/v5/public/funding-rate-history`，使用 OKX 的 `realizedRate`。资金费率特征均滞后 5 分钟，可用观察最大年龄 9 小时 |

冻结补充数据获取于 2026-12-17 UTC。每日币安 OI 取 UTC 日第一根的归档值，微观组另加入其高频变化。OKX 的可用盘口历史未取得，公开接口只取得近 3 个月的已结算资金费率。资金费率增量仅评最后一段，确保 OKX 训练段已有部分历史。OKX 资金费率计入模拟净表现时，用结算时已经结束的 5 分钟合约收盘近似结算标记价。持仓跨结算的判断为开仓时点之后、平仓时点及之前。缺少结算费率的跨结算交易在资金费率调整列留空，仍进入统一交易成本口径。

## 结果表

- `summary.csv` 按场所、时间窗、方法及多空汇总。准确率考核全部已发信号。误报率 `false_alarm_rate` 是未配对提醒占比。另给逐时点口径 `opportunity_fpr`，分母为没有任何对应严格提前机会的可评估 K 线，分方向统计时只看该方向。漏报率 `miss_rate` 是未捕捉的异动数除以异动数。
- `folds.csv` 记录训练、校准、测试行数和最后标签时点，`periods.csv` 按 30 日段汇总。`regimes.csv` 记录训练波动中位数划分下的方向、成本及触发情况。`ranking.csv` 给出评估期逐时点的严格提前机会 PR-AUC 与随机排序基线正例率，逐所逐方向逐段统计。
- `comparisons.csv` 给出对同窗量价树的配对分块重采样区间。每场所与时间窗使用同一组块采样，跨交易所不合并；区间双侧 95%，3,000 次，单项探索性。
- `costs.csv` 含两所每组、每侧的全部 27 种延迟、费用、滑点组合。进出均按固定名义折算。非重叠模拟取时间顺序中第一个可开仓信号，最多一个持仓。
- `alerts.csv` 与 `events.csv` 是逐条模拟提醒及事件匹配，可用 `venue,scope,method,i` 定位。行号从归档首日 00:00 UTC 的开盘开始，`ts_ms` 是出信号的收盘时间。窗口汇总重复保留同一信号的不同统计视图。
- `decisions.csv.gz` 保存全部有效预测时点，`side` 取 1（多）、−1（空）、0（观望）。缺失输入和分段隔离的行未评估，可用 `folds.csv` 对照。首轮共用量价组 `year`、其末 90 天子集 `year_last90`、主动成交同样本组 `micro`、以及资金费率可比较子集 `micro_last30`。末段的 `R15_*` 是从原归档按本轮评价分段重算成本和事件的基准，原 R15 文件和数字保留在上游。
