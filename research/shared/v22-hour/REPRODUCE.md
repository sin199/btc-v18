# V22-07 复算与交接

Linux、Python 3.12、NumPy 2.3.5、Node.js 24。使用 Git 仓库，保留断言。旧版纯计算来自 history/v15-v17 的 24c949d。核验脚本另从 [PR #11](https://github.com/sin199/btc-v18/pull/11) 提取 dbee5e9 的 calls.cjs，比对事先固定的源码哈希。只运行计算代码，不加载客户端和旧行情。

在仓库根目录，如果缺少对应 Git 对象，先取回旧提交。

```sh
git fetch origin history/v15-v17
git fetch origin refs/pull/11/head
```

以下完全离线。两次复算均从原始响应重新构建，比较所有表格字节。

```bash
set -eu
w=$(mktemp -d)
git worktree add --detach "$w/history" 24c949d38e00ae6fd6a97fd3a777c15f384f30eb
(
  cd research/shared/v22-hour
  sha256sum --quiet -c SHA256SUMS
  python -B test_hour.py "$w/history"
  for run in 1 2
  do
    python -B freeze.py evidence.jsonl.gz "$w/history" "$w/f$run"
    diff -qr frozen "$w/f$run"
    python -B score.py evidence.jsonl.gz "$w/f$run" "$w/s$run"
    diff -qr results "$w/s$run"
    python -B verify.py evidence.jsonl.gz "$w/history" "$w/f$run" "$w/s$run"
    python -B follow.py "$w/f$run" "$w/s$run" "$w/extra$run"
    diff -qr follow "$w/extra$run"
  done
)
git worktree remove "$w/history"
```

## 原始输入与检查

- [PLAN.md](PLAN.md) 9a96bb7，采集器 dbc4fd1，输入与原版调用 ab779a4，计分和合成测试 550ce1b，独立检查 e537afe。E、L 两段分别预热、计算与判定。原权重训练截止不可独证。
- evidence.jsonl.gz 保存匿名公开响应及请求元数据。原采集使用 `python -B collect.py NEW_CACHE` 和 `python -B collect.py NEW_CACHE --pack NEW_ARCHIVE.gz`。重抓的行情可能修订，复算使用封存文件。收到时间为本机采集时钟，不代表历史发布延迟。
- frozen 各段的 issues.csv 用 K 线开盘毫秒记录质量问题。hour.csv 的 R、H 为小时可用标志，reason 说明 H 的选择或拒绝。包含预热与末尾，不能除以判断期天数。分钟 OHLC 与五分钟冲突时，五分钟和涉及的分钟不参与特征与价格结算。另用原始 60 个分钟字段独立核验小时，未改写任何五分钟或结算价格。
- clock.csv.gz 以收盘 T 的 UTC 毫秒表示。R、H 为方向，1 多，−1 空，0 观望，空白缺测。各 gap 字段可同时为一。keep 只在 H 给出方向时取值，依据当时已知的 sigma。每个信号和抽查的观望均截去未来重算。历史 K 线间的一致性不证明实盘及时可得。
- 故障对照为每格单独遮挡一个旧小时。遮挡位置距离最近整点 84 小时，程序逐格检查它没有落入近期价格或历史同刻量依赖。在遮挡和冲突两种情形下单独运行小时校验；若遮挡后输入完全一致，复用该输入对应的确定性模型结果。合成测试另用实际删除旧五分钟的数组调用模型。两类人为故障均不增加自然观测数。
- results 各段的 calls.csv 为 H 全部发信。gained 表示 R 缺测。p1、c31、c46、c61 分别为 T 后一分钟开盘、31、46、61 分钟收盘。d30 等按自身可判分母。绝对变化达标率在 14 bp 边界用 1e−9 bp 浮点容差，核验用十进制价格。净变化没有资金费。风险敞口重叠，不能相加推算账户回报。
- summary.csv 单列保留、拒绝、共同、新增和多空。tests.csv 前两项比较保留减拒绝，第三项的每个被删信号贡献为原净变化的相反数，保留信号贡献为零。分母为全体可计价原信号。验证脚本独立解析响应、重建每个原始时点和冷却、重放旧版、展开波动公式、另算费用和重抽日期。

## 证据顺序

e4ac548 封存 1,763 份公开请求。17225cc 封存两段原版方向、可判掩码、故障对照及波动筛选。其后 4be6ab3 才记录到期价格和检验结果。[结果后登记](FOLLOW.md) f7b7a3c 只解释缺测与损益差异，补查程序仅读取提交的判定和计分。首轮合成测试曾将整点后第 30 分钟错误地算入上一小时冷却依赖。正式测试在计分前已更正这一预期，同时检查第 25 与第 30 分钟。模型未随之更改。

图与按日表由 chart.py 从决策时钟读取，展示两段全部日期。在本目录按需运行 `python -B chart.py frozen NEW_CHART`，需 Pillow 13.0.0 及 Noto Sans CJK SC 字体，按日数值以 chart/daily.csv 为准。
