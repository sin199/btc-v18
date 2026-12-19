# OC-01 复算手册

以包含本轮结果的提交为准。从仓库根在 Linux、Python 3.12 和 [NumPy 固定版本](../requirements.txt)下执行。不需要 API 密钥或 Git 历史对象。程序不会替换已有的输出目录。归档和结果均按 Git 原字节核对。gzip 文件的压缩字节可能因运行库不同而异，当前环境固定 mtime=0。

## 不访问网络的核验

历史输入与实测输入各自独立，先验证输入，再分开重算。完整 F 只在最后截止后、归档齐备时结算。

```sh
set -eu
p=research/oc01
out=$(mktemp -d)
python -B -m unittest discover -s "$p"
python -B "$p/history.py" inspect "$p/evidence/history.jsonl.gz"
for part in history forward
do
  python -B "$p/run.py" "$p/evidence" "$out/$part-1" --selection "$part"
  python -B "$p/run.py" "$p/evidence" "$out/$part-2" --selection "$part"
  diff -r "$out/$part-1" "$out/$part-2"
  diff -r "$out/$part-1" "$p/results/$part"
  python -B "$p/verify.py" "$p/evidence" "$out/$part-1"
done
```

- `inputs.csv` 锁定文件原始 SHA-256。历史包每行存一次匿名公开请求，含 URL、本机时间、状态和原文。按开盘时间验证网格、确认、OHLC 和 BTC 量。新取的老数据不含历史到达时间证明。
- `run.json` 指向 RR-03 的原清单，`manifest.json` 绑定两个方案与两个实测模块。分时文件 h00 至 h23 是 RR-03 同一组公开 OKX 快照和本轮判断的规范 JSON。h00 至 h07 只预热，h08 至 h22 实测，h23 仅结算。可将每行的 snapshot 与 [RR-03 证据](https://github.com/sin199/btc-v18/tree/research/rr03-day-b7764ff/research/rr03-day/evidence) 的 files.okx 中 snapshot.json 比较。公开接口的原始响应与校时由 RR-03 核验，无须跨仓取数据才能复算本轮。
- 标签用不到方向时保持独立。预测记录绑定最近 76 份快照摘要、清单摘要与记录时间，proof 绑定正式预测落盘时间和 SHA-256，ack 绑定凭据同步时间。提前量从 ack 使用的时间算起。没有及时写出的决策不回补。时间均为本机 UTC，Git 分时提交提供顺序记录，不是独立可信时间戳。
- [verify.py](verify.py) 仅共用时间常量，另从原文提价，以滑窗数组、四步后缀和、静默截止时间、涨跌序列和候选集合重算时机及匹配，展开成本式，按重抽日期数组直接索引日总数复核历史区间，独立重算 F 的逐时点差值和 13 组乘积。

## 读表

`t` 为信号 K 线开盘 UTC 毫秒，T 为 t+300000；`e`、`first` 为异动终点、启动位置的 K 线开盘毫秒。所有计分价格都按收盘时间和模拟入场时间定位。1 bp 等于 0.01%。

| 表 | 内容 |
|---|---|
| decisions.csv.gz | 连续决策格，逐格保留历史模拟或实测接收时间、V/R 排名、累积值、静默原因、提醒和 L/M 方向 |
| quality.csv、issues.csv | 输入与回执缺口，只有存在缺口时才写 issues |
| events.csv、alerts.csv | 事件和实发记录，未配对保留空格。完全无记录时省略对应明细文件，计数仍在 timing |
| timing.csv、direction.csv | 提前量和无方向配对，延迟后多空方向与成本，flat 为平手观望，all 包含平手 |
| tests.csv | OC-01 两个预定判据。F 时段不生成七日块区间 |
| forward.csv、confusion.csv | 仅实时段。OC-01F 每个时点的提前窗口和到期方向，以及时机二值判断的混淆矩阵 |
| factors.csv、dense_tests.csv | OC-01F 13 组末值和事前固定的两项检验。缺测时不报告 E |

## 原采集方法

`history.py download CACHE` 只读 OKX 公共 history-candles，`history.py pack CACHE --to NEW_FILE` 封存原始响应。再次请求的时间与行情修订可能不同。归档用于复算，无需再次请求。采集为避开 RR-03 首分钟轮询，在五分钟边界前后暂停历史请求。

`observe.py RR_LIVE OC_LIVE` 读取 RR-03 的同一窗口，不访问网络、写入源目录或执行交易。原开始时间后禁止新建清单。只有原观测窗口尚未结束时才允许在原目录接续。用 `archive.py RR_LIVE OC_LIVE DEST` 排他归档已结束小时，用 `replay.py DEST 小时数` 核验已封存判断。未来实验需另行登记，不能覆盖本轮。
