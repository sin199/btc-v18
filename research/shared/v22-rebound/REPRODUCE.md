# V22-06 离线复算

需要本仓库的历史提交 24c949d38e00ae6fd6a97fd3a777c15f384f30eb 和此研究分支。环境为 Linux，Node.js 24、Python 3.12、NumPy 2.3.5。保留 Python 断言。在仓库根目录，若缺旧对象先运行 `git fetch origin history/v15-v17`。以下不访问行情接口，不运行应用、看板或交易程序。

```sh
set -eu
w=$(mktemp -d)
git worktree add --detach "$w/history" 24c949d38e00ae6fd6a97fd3a777c15f384f30eb
(
  cd research/shared/v22-rebound
  sha256sum --quiet -c SHA256SUMS
  python -B test_rebound.py "$w/history"
  for run in 1 2
  do
    python -B feed.py evidence.jsonl.gz "$w/history" "$w/frozen$run"
    diff -qr frozen "$w/frozen$run"
    python -B score.py evidence.jsonl.gz "$w/frozen$run" "$w/results$run"
    diff -qr results "$w/results$run"
    python -B audit.py evidence.jsonl.gz "$w/frozen$run" "$w/results$run"
    python -B gaps.py evidence.jsonl.gz "$w/results$run" "$w/gaps$run"
    diff -qr gaps "$w/gaps$run"
  done
)
git worktree remove "$w/history"
```

## 输入与时钟

- [预案](PLAN.md) 在 9c07a14，采集器 b29918a。采集中看到部分格式和无量计数，按 [INPUT.md](INPUT.md) 记录缺口传播规则 7725920。行情处理和原版函数调用 1f91792，计分与测试 ab6d7db，独立检查 1d74fc1。归档工具在打包前调整了同段短页的排序。1b0ab56 封存原始行情，7f21a48 封存全部原始判断，8709916 保存两次复算一致的主结果。89b6f20 登记缺测补查。
- evidence.jsonl.gz 每条含公开 URL、本机请求纳秒时间、响应状态、正文和 SHA-256。原采集可用 `python -B collect.py NEW_CACHE`，打包用 `python -B collect.py NEW_CACHE --pack NEW_ARCHIVE.gz`。这些命令单独使用，重新下载会改变接收时间，也可能遇到行情修订。复算只认已封存输入。
- [质量](frozen/quality.json) 与 [缺测](frozen/issues.csv) 按原开盘毫秒计。分钟格按 1 分钟、成交和两价按 5 分钟。BTC 量用第 7 字段，USDT 成交额用第 8 字段，二者均从 1 数起。并行请求彼此独立。时间为 UTC。
- [时钟](frozen/clock.csv.gz) 以收盘 T 标识，含 28 天对照期。range 为震荡状态，vol_bp 为一小时已完成价格的波动，v15 是旧版纯计算结果。1 为多，−1 为空，0 为观望，空白为无法判定。模型特征含已收小时、同刻 20 日量比、标记与指数，逐个信号用截至 T 的数据切片重算。没有读取旧市场文件或旧版报告中的成交结果。
- [逐格表](results/ledger.csv.gz) 里 p1、p32 为相对 T 的开盘，c31、c46、c61、c62 为收盘。A_direction 只能在 T+31 知道，0 为前段平。B_target 只在原 V15 的震荡未对组标一。控制组见 [逐对文件](results/pairs.csv.gz)，rank 从 1 到 20，control_T 为参照时刻。control_accuracy 是过往 20 段中按相同方向判断的正确比例。参考位置可跨目标重复使用。
- [原始判断](results/initial.csv) 和 [新一段](results/summary.csv) 必须分开。abs50 与 same50 分别为绝对变化达 50 bp、按判断方向达 50 bp 的比例，金额相等处保留 1e−9 bp 数值容差。spaced65 是各组按时间贪心去重。settlement_crossings 按固定时刻统计，不能代替当期资金费。摘要以各行样本为分母。模拟结果为不计复投的每笔变化，不模拟账户。
- [主检验](results/tests.csv) 与 [门槛](results/verdict.json) 优先于所有分组。audit.py 不导入计分模块，另从原始成交价格用整数计价重建走势状态与标签、按时段枚举匹配、重算各组费用与 10,000 次区间。原版方向由 calls.cjs 的截断比较核验。匹配本身有重复使用和剩余差异，复算一致不能消除这些限制。
