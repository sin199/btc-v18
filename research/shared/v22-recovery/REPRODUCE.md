# V22-05 复算与核验

从共享分支 9f9b513 接手。读过 research/btc-lab 的 b7764ff 授权，参考 V21 对时钟与名单的区分。本轮与 V21 的四小时研究目的不同。未读取其他实验封存数据，未部署、推送或下单。上一轮的 30 天方向留档仍用原规则。

| 阶段 | 固定依据 |
|---|---|
| 方案与程序 | 05d17e9、af1c8b6 |
| 主结果 | 77a79f4 |
| 看到主结果后的机械对照 | 6b3c592、ef38df4 |
| 首次方向投票登记与实现 | c75ebd2、2e90412 |
| 方向结果与独立检查 | 13ffe94、f51b5cb |

## 在干净目录复算

从仓库根目录开始。Linux 小端、Python 3.12，使用 [研究依赖](../../requirements.txt)，保留断言。行情、当时的判断和计算所需输入均已归档，以下无需联网。若要从历史模型开始重新生成 V15 输入，先按[上一轮复算说明](../v22-persistence/REPRODUCE.md)执行。最新历史案例使用另一批分钟线，未进入训练、匹配和检验。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cd research/shared/v22-recovery
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c INPUTS.sha256
(cd ../v22-persistence && sha256sum --quiet -c INPUTS.sha256 && sha256sum --quiet -c SHA256SUMS)
(cd ../v22-first && sha256sum --quiet -c INPUTS.sha256)
(cd ../v22-exits && sha256sum --quiet -c INPUTS.sha256)
w=$(mktemp -d)
python score05.py "$w/results"
python controls05.py "$w/results" "$w/control"
python initial05.py "$w/results" "$w/initial"
python range05.py "$w/results" "$w/control" "$w/range"
python check05.py "$w/results" "$w/control" "$w/initial" "$w/validation"
for d in results control initial range validation
do
  diff -qr "$d" "$w/$d"
done
```

中文图表另用 matplotlib 3.10.8、Noto Sans CJK JP、XlsxWriter 3.2.9 和 openpyxl 3.1.5。继续在本目录执行，工作簿会从已固定的表读取数据并用 openpyxl 读回核对。不同字体及图形库可能产生不同的图片字节，以判分数据为准。

```bash
python -B example05.py "$w/example"
cmp example/case.csv "$w/example/case.csv"
python -B book05.py "$w/V22-05.xlsx" "$w/example"
```

## 研究时钟及数据

- 数据从 2025-12-16 00:00 UTC 开始的 365 天，BTCUSDT 与 BTC-USDT-SWAP 分开。旧模型与重训 R15x / R17x 以[上轮逐条输入](../v22-persistence/inputs)为准。原始 V15 的训练截止没有独立证明。后续行情用归档分钟线补齐最后标签。历史信号是程序回放，不能证明实际消息何时送达。
- i 是五分钟开盘序号，T 是收盘时刻。研究训练记录从 185×288 至 275×288−14 前，检验从 275×288 至 365×288−12 前。隔离区比最长 66 分钟标签更长。恢复特征到 T+31 为止，只在 30 分钟未对组拟合。标记 d45、d60 的起点是 T+1 开盘。fresh 在 T+32 开盘重新起算，终点 T+62。与上轮在 T+30 判断后再等一分钟的时钟相差一分钟，不能直接相减。
- [恢复主登记](PLAN.md)明确拟合和判据。unit_bp 为近一小时 60 个一分钟对数变化平方和除以 2 后开方换算的基点数，下限 1。dist 为原起点相对逆向基点数除以 unit_bp。首个恢复收盘 first 以原起点为第零分钟。没有使用最高价、最低价或最佳退出。标记 streak 表示任意连续五个收盘均有利。各分数不表示收益率。
- [事后匹配对照](CONTROL.md)不重估主模型。控制序号是同源五分钟序号，按过去 28 天同一 UTC 六小时区间、相同多空、同样前 30 分钟未对选 20 段。最短间隔 65 分钟。四组共 24,020 对，匹配会重用。过往时点在同一市场中相关，区间不含重新匹配变化。
- [独立首判](INITIAL.md)使用 28 天的滚动历史，日内也只取已成熟标签。相同交易所和相同 T 共用同一批投票，V15 和 R15x 的方向都不输入。没有要求候选必为历史发信点，前 40 段仅按状态距离选取。每个历史投票行的 40 个序号均已保存。默认延迟 1 分钟。0 延迟使用当时收盘。费用按前轮 net 与资金结算计算，起点不含、终点包含。误差重采样按五分钟开盘日分组，90 个日子成对循环抽取七天块，保留无信号日，按样本数加权。不同实验的区间仅适用于各自登记的比较，不涵盖此前多轮研究。
- [检查脚本](check05.py)逐行核对原始分钟标签、截断后特征、训练参数与最优条件、费用、配对抽样和控制行，核对全部 16,176 个方向投票及 48 组完整近邻重选。[检查结果](validation/summary.csv)记录 160 次截断复算，四组最大平均梯度绝对值低于 0.00000002。重跑原始结果、匹配、投票使用新输出目录逐字节比较。复算一致不保证未来有效。

## 文件导航

- results/controls.csv.gz 为 2,696 条原始判断。results/candidates.csv.gz 为 1,201 条研究记录，另有训练行、权重、误差、费用、分组和观望结果。
- control/points.csv.gz 与 pairs.csv.gz 对应追加对照。comparison.csv 中 raw 和 normal 的 delta 为对照误差减距离模型误差，其他行为实际比例减对照。
- initial/indices.csv.gz、ledger.csv.gz、summary.csv 与 tests.csv 保存所有投票来源、预测、辅助计分和主检验。0 为观望，1 为多，−1 为空。选观望不计为一次正确或一次交易。初判主比较单独使用中性 0.5 记分。按多空分组时分母为实际发出该方向的记录。
- example 仅是独立的新行情案例。后续接手从[历史快照日志](../v22-persistence/LOG.md)开始，延续已固定的规则，不将事后补录混入提前留档。
