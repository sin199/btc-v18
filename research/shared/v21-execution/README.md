# V21 · 入场与止盈止损

[研究报告](report.md) · [逐笔复盘](review.html) · [主预案](plan.md) · [旧版信号](sources.md) · [原到期检查](short-plan.md)

**当前结论**　主段所有来源和场所的 21 种组合，多空合计每笔扣费后均值都小于零。初始止损能削减尾部亏损。保留研究记录，未更改线上提醒、模型或账户。

## 复盘

将 [review.html](review.html) 保存到本地并用支持 JavaScript 的现代浏览器打开。数据内嵌，可离线使用。选择来源、交易所、入场、退出和时间，或试用三个 V17.1 示例。默认打开 OKX 11 月 17 日保本线穿越的案例。页面采用 60 分钟主回放，较早段只在 Clean 下可选。V15 与 V17.1 缩短期限的补充结果单列在 [short.csv](short.csv)。

## 离线复算

在仓库根目录起步，Linux、Python 3.12、[固定依赖](../../requirements.txt)、GNU coreutils。保持断言开启。一次复算在新临时目录中生成文件，再与归档按字节核对。无需 API 密钥或重新拉取行情。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cd research/shared/v21-execution
o=$(mktemp -d)
sha256sum --quiet -c INPUTS.sha256
sha256sum --quiet -c SHA256SUMS
python3 replay21.py --output "$o/results"
python3 verify21.py --results "$o/results" --output "$o/audit"
python3 short21.py --results "$o/results" --output "$o/short.csv"
python3 build_review.py --results "$o/results" --output "$o/review.html"
diff -rq results "$o/results"
diff -rq audit "$o/audit"
cmp short.csv "$o/short.csv"
cmp review.html "$o/review.html"
```

[market21.py](market21.py) 对齐 W09、W10 和四版研究的原信号及价格。币安分钟开高低收来自 [24 个公开交易所压缩包](sources.csv)，仅保存入场到到期可能用到的分钟。需要重新取数时可另用 `python3 collect21.py --output "$o/download"`，需联网及 curl，按官方 SHA-256 校验原包后可比较 sources.csv 和 bn-minutes.csv.gz。OKX 复用 W05 前段逐笔聚合和仓库后段分钟数据。以同所五分钟行情核对开高低收及成交量。

[rules21.py](rules21.py) 按 0.1 USDT 整数档计算信号距离和触发。回放以本所成交价判断，不使用未来结果列。[replay21.py](replay21.py) 逐条核对 Direct+Hold 与归档的价格、方向和净值。[verify21.py](verify21.py) 复用行情读取，以另一套带方向符号的价格计算和逐分钟循环复核信号、成交、移动生效、跳空、成本、资金费、并发和四个主区间，含多空同分钟双触与跨线回归用例。[short21.py](short21.py) 同时用截断与短期限模拟比对，核对 V17.1 的 V15 父信号和共同到期价。

## 数据字典

- [逐笔记录](results/trades.csv.gz) 含 5,686 条来源信号乘 21 个情景，共 119,406 行，含 59,374 行模拟成交。情景共享同一批行情，不能当作独立样本。主键为 venue、source、period、i、entry_rule、exit_rule。bn 与 okx 分别为币安 BTCUSDT 永续、OKX BTC-USDT-SWAP。side 为 +1 多、−1 空，[汇总](results/summary.csv)另有 0 表示方向合计。
- i 为信号五分钟线索引，第 0 根开于 2025-12-16 00:00 UTC。signal_ms 是 i 收盘，decision 为确认行，start 是实际模拟入场行。close、distance、trigger、entry、initial、target、be、stop、exit_price 依次为信号收盘、R、确认阈值、入场、初始止损、固定止盈、参考保本、最后止损、退出。价格为 USDT，滑点计入盈亏。skip 表示放弃。
- 时间为 Unix 毫秒。退出在闭区间 [exit_ms, exit_end_ms] 内。width 为分钟数，0 表示开盘或到期边界，1 表示分钟内触线。gap 标记开盘越线，dual_bar 标记同五分钟双触，double 标记同分钟内无法定先后。[移动记录](results/moves.csv.gz) 含 10,769 次调整，active_i 为首次生效的开盘行，extreme 为此前持仓有利极值。[分钟覆盖](results/coverage.csv.gz) 按交易所和五分钟行去重。
- gross_bp 为未扣成本变动，net_bp 扣参考费滑，per_signal_bp 对放弃填零，expiry_bp 为同入场持有到原期限的净值。funding_bp 另按 UTC 00、08、16 点结算，入场边界不计，退出边界计，缺标记价用上根收盘标记价，缺结算记录保留未知。funded_bp 含资金费。accepted_serial 为一次仅等待或持有一笔时是否接收该信号。
- [主检验](results/tests.csv) 只对 Clean 主段计算区间与通过条件。[等待归因](results/attribution.csv)、[退出归因](audit/exit_effect.csv)、[复核计数](audit/checks.csv)、[退出原因](results/exits.csv)、[30 日分段](results/segments.csv)、[顺序情景](results/serial.csv)、[压力测试](results/stress.csv) 分列。压力测试改变成本时不重设保本线，changed 为净值变化的成交行数。short.csv 的 vs_60_bp 是缩短期限后每笔均值减去主回放每笔均值。

## 版本交接

共享分支起点 f4339ad。预案 a09b58b，旧信号补充 228412d，行情输入 3ecda05，实现 64b8211，主结果 239ff09，独立复核 d636fed，离线复盘 5b3012d，原期限补充 1c3566e、4e57a5e。与并行 W11 分目录保留。后续使用新数据须单独登记区间与规则，保留现有结果用于同口径比较。
