# W05 复算与交接

[研究报告](report.md) · [主方案](plan.md) · [主结果](results/tests.csv) · [逐笔复核页](review.html) · [额外诊断](followup.md) · [OKX 历史扩展](extension.md) · [幅度对照](scale.md)

原始方案 c30b3ea，主结果 a97b9bb，幅度诊断修正 c098cd1，扩展方案 de6ff1a。所有实验在研究目录内进行。请下载本目录的 **review.html** 后离线打开，可切换两所、16 种规则和 12 种成交假设，在图上选择一笔或切换极值。信号按归档固定，选择成本不重算模型门槛。

## 离线复算

在本分支仓库根目录使用 Linux、Python 3.12、GNU coreutils。依赖见 [requirements.txt](../../requirements.txt)，可先运行 `python -m pip install -r research/requirements.txt`。请保留 Python 断言。所有输出使用新路径。无需联网、编译、API 密钥或交易权限。

```bash
set -eu
w=research/shared/w05-absorption
o=$(mktemp -d)
echo "$o"
(cd "$w" && for f in INPUTS.sha256 SHA256SUMS AUDIT.sha256 EXTENDED.sha256 REVIEW.sha256 SCALE.sha256; do sha256sum --quiet -c "$f"; done)
python "$w/study.py" --output "$o/results"
diff -rq "$w/results" "$o/results"
python "$w/audit.py" "$o/results" --output "$o/audit"
diff -rq "$w/audit" "$o/audit"
python "$w/controls.py" "$o/results" --output "$o/controls"
diff -rq "$w/controls" "$o/controls"
python "$w/tail_check.py" "$o/results" --replay "$w/tails" --output "$o/tails"
diff -rq "$w/tails" "$o/tails"
python "$w/extend.py" "$w/history" --output "$o/extended"
diff -rq "$w/extended" "$o/extended"
python "$w/scale.py" "$o/results" --output "$o/scale"
diff -rq "$w/scale" "$o/scale"
python "$w/build_review.py" --output "$o/review.html"
cmp "$w/review.html" "$o/review.html"
```

在相同环境主回放、独立审计、追加对照与早期扩展重放一致。跨平台数值库或 gzip 版本可能有末位差异。程序检查上游 W01、W03、A03 和原始数据校验清单，旧依赖若发生变化可在报告提交对应的独立工作树复核。

交互测试可选，另需 Chromium 和 Python Playwright。实测 Chromium 156、Playwright 1.62。用浏览器的离线模式载入文档内容，核对 384 个费用、延迟、模型和交易所组合，另测极值、前后切换、浅深色和 320 至 1100 像素宽度。命令为 `python "$w/test_review.py" "$w/review.html"`。

## 如何重建新增行情

下列命令另需 curl、unzip、支持 C++17 浮点 from_chars 的 g++ 和约 5 GB 可用空间。请在仓库外缓存大文件。程序只请求公开市场数据。交易所可能事后修订，复算优先用冻结副本，重新采集差异应另存。

```bash
set -eu
w=research/shared/w05-absorption
x=$(mktemp -d)
python "$w/collect_minutes.py" --cache "$x/latest" --output "$x/inputs"
diff -rq "$w/inputs" "$x/inputs"
python "$w/tail_check.py" "$w/results" --output "$x/tails"
diff -rq "$w/tails" "$x/tails"
python "$w/download.py" --cache "$x/raw"
python "$w/aggregate.py" --cache "$x/raw" --output "$x/history"
diff -rq "$w/history" "$x/history"
python "$w/check_tape.py" "$x/history" --cache "$x/raw" --output "$x/samples.csv"
cmp "$w/samples.csv" "$x/samples.csv"
```

- [本所输入](market.py)从 [V18 归档](../../README.md)、[W01](../v19-window/README.md) 和 [W03](../w03-abstain/README.md) 恢复五分钟线、资金费与 Neutral。币安一分钟总量及主动买量汇总与五分钟数据核对，收盘取最后一分钟。OKX 用逐笔成交号、分钟 OHLCV 和五分钟 OHLCV 核查。第 0 日从 2025-12-16 UTC 开始，开盘行 i 的决策时间为 `1765843200000 + (i + 1) * 300000` 毫秒。
- [新增 40 小时](inputs/)使用币安 BTCUSDT U 本位一分钟 K 线与 OKX BTC-USDT-SWAP 逐笔日包。每张 OKX 合约按 0.01 BTC 计。16 日再核对 W01 主动买量，17 日再核对币安五分钟及 OKX 主动成交统计。API 校验值为紧凑格式 JSON 行数组摘要，ZIP 用原始字节。OKX 第一天有 2 根旧缺值，第二天统计与逐笔有两对相邻分歧，分别相差 0.0023 与 0.1098 BTC。6 根及受影响窗口排除，440 / 468 个候选时点可用。[异常](results/issues.csv)
- [补回早期 OKX](history/)将 UTC+8 日包裁至 UTC 日 0–183。原包按日校验 SHA-256，逐行读取买卖方向，数量转换为整数聪，核对编号、时序、五分钟总量与开高低收。每包另取一分钟，用 Python Decimal 独立核算共 852,208 笔成交。[抽查](samples.csv) · [核验统计](extended/coverage.csv) · [缺测](extended/issues.csv)。扩展只在内存中连接旧归档，不改上游文件。未把没有分钟记录的时点当零成交。
- 主段 90 日使用 W03 原始就绪掩码，币安 594 个未就绪时点不发信，主段两所均无额外损失。较早 150 日与较早 30 日是独立测试窗口，前者 OKX 追加部分在 [extended](extended/)。主表中的币安同段是 older。窗口末 12 个决策全部剔除。较早 OKX 无法核算资金费的交易，其 funded_bp 留空，默认成本表现仍保留。

## 模型和验证

1. [特征](absorption.py)每根由五个已结束分钟生成。以 i−299 至 i−12 共 288 根为过去基准，至少 1,368 个有效分钟，最新一小时完整。为保证 Lag 也能计算，当前与上一根的成交特征均须可用。受阻代理用分钟收益和有符号净流平方根估算，不依赖 OI、盘口或跨所输入。
2. [预测](predict.py)每折以 d 为测试起日。第 d−60 至 d−31 日训练，第 d−30 至 d−1 日校准，各自最后 12 根隔离，标准化仅用本所拟合行。两侧分量为正部及负部贡献，含另一方向的零值。测试不读取未来盈亏。Price、Flow、Impact、Lag 采用原时点，预测平分沿用 Neutral。Time 系列按自身冷却，平分观望。原提醒校验和资金费对齐延续 W03。
3. [回放](study.py)先发信再计分。1 多、−1 空、0 观望，未就绪为空。终点 e 对 e−12 收盘同向至少 1%，之前 12 根没有同向达标。普通匹配要求 e−12 ≤ i ≤ e−2，早于首次走出 25 bp 的收盘 first，从 i 收盘和 i+2 开盘至 e 至少剩 75 和 50 bp。每个事件取最早未使用的同向合格提示，提前十分钟再须 i+2 ≤ first。模拟交易在 i+1、i+2 或 i+3 开盘入场，固定 i+12 收盘退出，结算按开仓后至退出时对齐。
4. [独立核对](audit.py)以分钟前缀差复算冲击，直接解惩罚最小二乘方程，核对全部幅度预测、校准门槛、冷却、配对、成本、资金费及主区间。对第 335 日开始的测试折改变中点之后的价格、成交量和主动买卖方向，检查此前特征和预测不变。复用同一逻辑回归求解器，不能据此证明历史数据未修订。
5. 第一版幅度诊断在预测两侧都为零时未沿用原方向，造成单独的 payoff 表与交易账本不一致。修正后原时点与账本对齐，假设全网格时平分计观望、无成本。主结果、预警、配对和其他表逐字节未变。两所 Impact 在原时点分别有 34 / 49 次平分。

## 查表

| 问题 | 文件 |
|---|---|
| 看到了什么、发了什么 | [折边界](results/folds.csv) · [预测](results/decisions.csv.gz) · [校准](results/calibration.csv.gz) · [特征名](results/features.csv) |
| 盈亏、事件与成本 | [逐条提醒](results/alerts.csv.gz) · [事件](results/events.csv.gz) · [分方向汇总](results/summary.csv) · [压力测试](results/stress.csv) |
| 误报和漏报 | [误报](audit/false.csv) · [未提前命中原因](audit/misses.csv) · [相对原提醒的增减](results/changes.csv) |
| 模型是否有效 | [提前与异动概率](results/quality.csv) · [幅度](results/payoff.csv) · [成对得失](results/paired.csv) · [区间](results/tests.csv) |
| 探索性诊断 | [对照](controls/) · [极端路径](tails/) · [幅度误差](scale/) · [历史扩展](extended/) |

逐日归属用开盘行所在 UTC 日。seg=0 为所在窗口的汇总。不同方法对同一市场重新匹配，不能相加。主表的误报分解先看事件是否存在，再看是否已启动、剩余空间、延迟后空间、方向和占用。漏报原因表按提前十分钟口径统计，包含普通命中但未达提前量的事件。
