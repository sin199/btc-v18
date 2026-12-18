# V21 · 趋势信号交易复核

[结果和决定](report.md) · [160 笔交易](review.csv) · [预案](plan.md) · [数据处理](data.md) · [首轮 V21](../v21-execution/README.md)

本轮检验 V16 原始趋势规则和 V21 短持有规则。较早历史未过门槛。无实盘入口。输入来自 [Binance 月包与公开接口](inputs/sources.csv)、[W11](../w11-expansion/README.md) 和[四版历史研究](../../codex-b/versions/README.md)。

## 复算

仓库根目录开始。Linux 小端、Python 3.12、[仓库固定依赖](../../requirements.txt)、Node.js 24。只重跑 Python 回放和生成对照表无需联网。独立 JS 核验与可选的原始行情构建还需要历史提交 24c949d38e00ae6fd6a97fd3a777c15f384f30eb。若本地没有，可先运行 `git fetch origin history/v15-v17` 获取该提交。

```bash
set -eu
cd research/shared/v21-trend
export OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
o=$(mktemp -d)
sha256sum --quiet -c INPUTS.sha256
sha256sum --quiet -c SHA256SUMS
python3 test_trend.py --output "$o/results"
python3 review.py --results "$o/results" --output "$o/review.csv"
diff -rq results "$o/results"
cmp review.csv "$o/review.csv"
python3 verify.py --results "$o/results" --output "$o/checks.csv"
cmp checks.csv "$o/checks.csv"
```

若需要从原始行情重建输入，另用 `python3 collect.py --cache "$o/cache" --output "$o/inputs"`。该命令需要 Git 历史提交、curl 和网络。每个压缩包按交易所公布的 SHA-256 核对。API 内容日后可能修订，比较 sources.csv 后再决定是否需要另建窗口。candles.npz 中 perp 为 2021-03-01 起五分钟开高低收、成交量和主动买量，spot 为同期逐小时现货总量和主动买量，anchor 为原参考年同口径现货量。参考年永续来自仓库 binance.bin。成交量单位为 BTC。

## 数据字典

- [信号](results/signals.csv) 和[移损](results/stops.csv) 以 sample、model、t 连接。history 是较早四年，reference 是参考年。Trend 为原逻辑，NoFlow 为取消主动成交确认的单独回放。t 是信号收盘，end 是退出决策时刻，at 是新止损计算时刻，均为 Unix 毫秒。s 取 +1 多、−1 空，price 为信号价，initial、stop 为初始及最后或本次止损，peak 为有利收盘极值，均以 USDT 计。days 是最长天数。
- [逐笔执行](results/trades.csv) 的 Delay、Hold、Stop、Runner 与 Trend 同一入场信号，NoFlow 单独配对。entry_ms、exit_ms 标记模拟成交时间，width_min 为 5 时退出在从该时刻开始的五分钟内，0 时取边界价格。entry、exit_price 为滑点前参考报价。gross 为毛基点，net 扣费滑，funding 为带方向的资金费，funded 再计资金费，stress 为高成本含资金费。正号代表收入。proxy_slots 为使用替代标记价的次数。
- [汇总](results/summary.csv) 的 period 按入场年或方向分别统计，closed 为排除未平仓，sum_bp 为固定单位名义金额逐笔累计，closed_dd 为只按平仓统计的最大回撤，mtm_dd 包括持有期间五分钟收盘估值。每个分组单独起算。不要把不同退出情景当作独立成交样本。
- [核验](checks.csv) 覆盖 362 个策略开仓事件、4,975 次移损、1,002 行含对照的执行记录。[reference.cjs](reference.cjs) 检查历史代码的 Git 对象哈希，只调整小时缺失检查与对照组主动量开关。无现货 OHLC 参与信号。核对原引擎的开平仓、方向、触发、初始线和每次移损。[verify.py](verify.py) 另算短持有触线、成本、资金费和配对区间。逐笔移动线只在趋势策略输出，首轮 60 分钟的既有复盘页未变动。

起点 5df9acf，方案 a507dc0，输入 ac83263，实现 7b51935，结果 c391f1f，复核 31f698f。保留并行研究成果。
