# LC03 复算与交接

本轮在独立研究分支 `research/v23-reaction-7151c19` 从 [7151c191](https://github.com/sin199/btc-v18/commit/7151c191d6aa78a546245dde2cb1a2ecabe2e4bf) 继续。仅新增本目录。未运行线上应用、未接触封存前瞻、未触发消息或交易。

## 行情与时序

- [RF01 取数说明](../receipt-flow/REPRODUCE.md)和[行情校验代码](../receipt-flow/market.py)记录币安 BTCUSDT 永续和现货一分钟柱、首笔成交与标记价格资金费。BARS 为已核验的 perp.npy、spot.npy 所在目录。ARC 指向[历史公开资料 fa1e36b](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes) 的 research/shared/direction-regimes。用到 index_gap/rank-market/first.npz、onset_clock/settlements.csv 及 premium/market/waves.csv.gz。本轮复用本地公开归档，按代码所列 SHA-256 重新校验，没有重新下载全量行情。
- 分支克隆时保留相邻 lead-clock、lead-side、receipt-flow。复用已发表 V 的时点和对照。V 的上游筛选本身有方向依赖，不能把本轮结论外推到任意开仓时间。行情与 LC01、LC02 已重复使用。独立实现验证数值可复算，不构成新市场样本。
- 每季在前 12 个月的五分钟决策网格分别重建两个训练组。决策留空七天，最后一个标签最晚可用时间与检验开始至少相距 602,930,001 毫秒。训练期内部近邻可能集中于同一天且标签重叠，256 票不是 256 次独立试验。日期重抽保留 369 个无预警日，不校正跨研究选择。没有根据结果调整门槛。
- 时钟为 UTC 毫秒。t 是 T，lag 为相对 T 的总分钟数。原 X 使用 2/5，晚发及其对照使用 3/6。T+1 收盘后的抓取与推断耗时包含在假设的发送后延迟中，未实测。entry、exit 以美分计，entry_ms、exit_ms 是首笔相对分钟边界的毫秒偏移。首笔必须在 10 秒内、非异常、同开价且有成交。资金费按实际首笔时间左开右闭。first 为相对收到分钟的首次触线偏移，−1 表示超时、−2 表示证据不足。侧别 1 为多、−1 为空，汇总 0 为全部。
- [事后拆解](decompose.py)中 early 为 X 原发，wait 是 X 晚发，response 是 Y，before 是 B。attribution.csv 的 delay 是发送后的延迟。各项先按 X 原方向分组。upper.csv 的每个时点只有五种有效选择情况，两档都可命中、只能快档、只能慢档、可任选一档、均不行。以枚举分配和独立动态规划验证最弱档事后上界。不输出挑选时点或建议方向。

## 重放命令

在本目录以 Bash 执行。两个行情变量均为绝对路径，工作目录为新目录。使用 Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、XlsxWriter 3.2.9、openpyxl 3.1.5。

~~~bash
work=$(mktemp -d)
bash replay.sh "$BARS" "$ARC" "$work/replay"
python -B workbook.py "$work/replay/out" "$work/V23-LC03.xlsx"
cmp V23-LC03.xlsx "$work/V23-LC03.xlsx"
sha256sum -c WORKBOOK.sha256 FINAL.sha256
~~~

从 GitHub 重新克隆 4b7f353，重新训练、计分和交叉复核，所有 CSV、近邻存档和三项独立报告按字节一致。不同浮点环境或压缩库可能改变文件字节。分阶段提交如下。

| 提交 | 内容 |
|---|---|
| 439562c | [事前假设和主指标](PLAN.md) |
| b1e8949 | [预测](predict.py)、时间边界及缺量等四项测试 |
| 9d53b28 | [锁定 614 条预测](out/calls.csv)、训练边界和 314,368 个有序近邻时刻 |
| 08368f7 | [收价、改判与成本](reprice.py) |
| b7bf0e2 | [结果表](out/summary.csv)、逐笔及各项对照 |
| 6b75744 | 三项独立重算与逐表校验 |
| 5caaf1c | 计分后追加等待影响和可行性上界 |
| 4b7f353 | [复算脚本](replay.sh) |
| ffece82 | [中文工作簿](V23-LC03.xlsx?raw=true)和回读脚本 |

## 交叉验证

1. [模型复算](verify_fit.py)使用 pandas 滚动窗口和 SciPy 距离全排序，核对 16 个训练组、614 行、2,456 项票差和两套近邻序列。没有缺量退回。[报告](check-model.json)
2. [路径复算](verify_score.py)独立核对 2,456 条基础路径、8,596 条模型记录及 6 张表。用分钟行情重新构造去重波段并逐条对照归档，检验期 10,314 段。价格与计数精确相同，金额误差限 1e−10。[报告](check-score.json)
3. [改判复算](verify_pairs.py)显式抽取七日块重建 10,000 条日期序列，核对 12 个改判分组和 10 个区间，最大绝对误差 0。[报告](check-pairs.json)
