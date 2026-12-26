# 复现与交接

在独立分支 `research/eth-lead-5ec3701` 的 `research/shared/eth-lead` 目录，使用 Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、curl、sha256sum 和 diff。开启 Python 断言。以下命令接受一个仓库外的公开行情缓存目录，首次运行需访问 [Binance Vision](https://data.binance.vision/?prefix=data/futures/um/monthly/)。

```sh
sh repeat.sh "${TMPDIR:-/tmp}/btc-eth-el01-public"
```

脚本首先检查随附清单和四项边界测试，在新的临时目录重建文件。各阶段按已发布的上游清单读取数据并把重建结果与原文件比较，未覆盖任何历史输出。成功时最后打印十行 OK。首次下载逐包核对官方 CHECKSUM 和 ZIP 内文件名。再次运行时核对缓存和 [sources.csv](sources.csv) 中的摘要与行数。若后续官方修订归档，保留差异并另起版本。跨平台压缩和浮点序列化可能改变字节，需要比对解压后的字段再定位差异。

## 数据

61 个月各四个公开月包，共 244 个。BTC、ETH 五分钟线各 534,528 根，BTC 一分钟线 2,672,640 根，资金费记录 5,568 个。时间戳无缺口，但三组 K 线分别有 55、36、308 根零成交。无量不插值。官方 BTC 五分钟线与一分钟聚合有 [12 处差异](results/mismatch.csv)，其中开高低涉及 6 根，量涉及 10 根，收盘无差异。按[事前处理方案](QUOTES.md)，主项 1,101 条在 T−15 至 T+65 分钟内均未撞上差异，剔除差异窗口后结果相同。该标记没有排除更早历史尺度的影响。分钟开盘无法还原真实消息送达和成交。

## 分阶段记录

|环节|提交前缀|可检查的文件|
|---|---|---|
|原预案、行情读取及选时、阈值冻结|6e0a9556 → adc37dce → f2f8aecd|[PLAN](PLAN.md)、[archive](archive.py)、[screen](screen.py)、[数量表](locked/counts.csv)|
|独立选时检查|1b66cb82|[verify_selection](verify_selection.py) 重建 175,292 个时间格与阈值，见[记录](selection-check.json)|
|定价、结果与独立核价|7612d912 → a3ebeaa1 → 8d3f3dd3|[value](value.py)、[verify_prices](verify_prices.py)、[记录](price-check.json)。两个延迟各 160,104 个窗口，最大绝对误差小于 0.000000001 bp|
|统计程序与结果|7a87b32c → 0b152c75|[report](report.py)、[主表](stats/summary.csv)、[月份](stats/calendar.csv)、[区间](stats/intervals.csv)|
|追加诊断、匹配、锁定|3c659a0a → e6940522 → 41ca4fe4|[MATCH](MATCH.md)、[match](match.py)、[配对清单](matched/pairs.csv)|
|配对核价与结果|34e2ff7a → 64ffa9cd|[compare](compare.py)、[对照表](matched/scores/paired.csv)|
|独立统计、匹配和配对核价检查|02def930|[verify_stats](verify_stats.py) 检查[六张表](stats-check.json)，[verify_match](verify_match.py) 重建 [2,111 对](match-check.json)，[verify_paired](verify_paired.py) 复算[两档延迟的逐项数值和 48 行汇总](paired-check.json)|

已从核验过的缓存完整重跑，原始清单、锁定数据、主结果、配对结果和五份独立检查记录逐字节一致。独立复核指使用不同实现检验同一批归档，不增加独立行情样本。[边界测试](test_edges.py)另外覆盖冷却恰好到期、历史窗排除当期、20 bp 严格边界、同分钟双触和零量。人工测试数据仅用于测试。

## 读表

- `t` 为 UTC 收盘边界的毫秒时间戳，`delay` 和 `h` 为分钟。`alert` 是主规则，`raw_alert` 是没有强度排名门槛的同冷却对照。`side` 在主表代表 ETH 判断，在配对表代表逆 BTC 判断。汇总中 1 表示多、−1 表示空、0 表示合计。配对明细中 0 代表 BTC 平价，`control=0` 代表没有配对。
- `summary.csv` 中的年份为分段起始年，从当年 12 月算至下一年 11 月。`lead.csv` 的 `move` 按实际先触方向分机会，提醒总量按预测方向分组。主表 `correct` 只计终点方向。`lead` 为首次触及发生的分钟序号，从起点 0 开始。`first` 为 1 或 −1 时方向可判，2 为双触，3 为路径无量，0 为未触。
- `accuracy`、`diff` 和相关区间使用小数比例。`gross`、`net`、`stress` 用基点表示，净幅计入两端成本和资金费。以提醒所在连续 7 天为一块，保留最后不足 7 天的一块，重抽 10,000 次。主项种子 261226，配对诊断 261227。区间只描述所选样本和分块方式下的波动。
