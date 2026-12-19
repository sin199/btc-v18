# 新行情交接与核验

[已固定的观察规则](JOURNAL.md) · [主报告](README.md) · [历史原档](../v22-hold/results/confirmation.csv)

只接续会话，不在后台运行。[snapshot.py](snapshot.py) 复用第三轮的公开行情采集器。输入为两所已完成的一分钟永续成交线和五分钟成交、指数、标记价。首次导入从 2026-12-19 00:00 UTC 接续第三轮。每次只增量下载新的一段，保留端点、原始响应、时间和文件校验值。未访问账户。

[clock.cjs](clock.cjs) 仅载入固定历史版本的纯计算，重算每个时点时也做一次物理截断，复核仅取已收盘数据。对每个快照，[journal.py](journal.py) 校验每分钟连续性、价格聚合、原始判定和过去已填的每个字段。旧行不能消失，非空字段不能更改。新快照只能补上新到期的值或新时刻。旧文件单独留存。快照名为 UTC，表内 beijing 为北京时间。

## 离线重建

沿用[复算说明](REPRODUCE.md)的干净历史工作树，以下操作在本目录、移除该工作树前运行。日志程序仅需 Python 标准库和 Node 24。

```bash
sha256sum --quiet -c JOURNAL.sha256
python -B test_journal.py
python -B journal.py "$w/history" snapshots "$w/replay"
diff -qr journal "$w/replay"
```

## 下次会话追加

**旧流程已冻结，仅供复原早先实验。后续接手请使用本文最后的「新流程」。**

只在下一个完整五分钟边界已过去后运行。用实际已收盘的 UTC 截点，检查两个交易所完整返回且各文件名与 UTC 对应。数据不完整或字段冲突时先排查，不能覆盖旧文件。

```bash
set -eu
stamp=$(( ( $(date -u +%s) - 30 ) / 300 * 300 ))
end=$(date -u -d "@$stamp" +%Y-%m-%dT%H:%MZ)
name=$(date -u -d "@$stamp" +%Y%m%dT%H%MZ)
python -B snapshot.py "$end" "snapshots/$name"
python -B journal.py "$w/history" snapshots "$w/check-$name"
cp -n "$w/check-$name/$name.csv" journal/
sha256sum snapshots/"$name"/* journal/"$name.csv" >> JOURNAL.sha256
sha256sum --quiet -c JOURNAL.sha256
```

表内 side 为原始方向，多为 1，空为 −1，观望为 0。passed 是五分钟后通过，risk 是复核仍有效且危险分超阈值。d30、d45、d60 为各时点的原方向对错，fresh 是对所有原始判断把起点推后五分钟的对照。仅 passed 为真时才算 V17.1 发出判断。later30 只度量后半段。结果 1 为对，0 为未对。空白表示尚未到期或不适用。period 按原判断时间分组，history 仅回放，study 为观察期，tail 仅补到期。五分钟行情数据用开盘时间戳，第三轮确认表的 t 和本表 t 均为判断收盘，按交易所和 i 对齐。

## 2026 年 12 月 19 日北京时间 08:40 核对

- [08:35 第一份快照](journal/20261219T0035Z.csv)含 784 个五分钟判断时点。[08:40 追加快照](journal/20261219T0040Z.csv)含 786 个，每所增加一个，25 条原始方向不变。其余为观望。覆盖从 12 月 18 日北京时间零点开始的历史片段。都不进入未来 30 天样本。
- 币安 06:55 原方向为空，07:00 复核通过。等一分钟的 60 分钟终点为 08:01，45,621.8 到 45,755.1，判错。OKX 同时的空未通过复核，仍保留其新起点对照。
- 币安 07:55 原方向为多。07:56 的基准为 45,760.0，08:26 收在 45,713.2，30 分钟未对。08:00 的复核也为多，08:01 的基准为 45,755.0，08:31 收在 45,802.6，30 分钟对。这里换了起点也换了终点。
- 08:30 至 08:35 币安从 45,769.8 涨到 46,266.9，OKX 从 45,769.1 涨到 46,260.7。这两笔五分钟涨幅约 1.09% 和 1.07%。不能回头将此前已到期的方向错误改成正确，也不能将 08:40 当作 07:55 信号的 45 分钟终点，按一分钟延迟应到 08:41 才满。

### 08:41 单分钟到期核对

币安 07:55 的多到 08:41 满 45 分钟。[已收盘的公开分钟线](https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m&endTime=1797640859999&limit=1)收在 46,117.4，高于 45,760.0，这一项正确。于是该条 30 分钟错、45 分钟对。它和 08:00 的复核均为上轮已回放的历史记录，并非在本轮 30 天观察期内产生。这个例子只说明两个固定时点可能不同。

[补查表](due/check.csv)单独保留，08:40 的快照未改。仅币安有这次到期的记录。运行 `python -B due.py journal/20261219T0040Z.csv due/bn0841.json.gz "$w/due.csv"` 后与 due/check.csv 比较。后续若包含 08:41，必须与本次已冻结的收盘价和判分相符。截至 08:41，08:00 的复核还需等到 08:46 和 09:01，07:55 原方向的一小时、后半段需等到 08:56。

### 08:45 快照

[本次接续](journal/20261219T0045Z.csv)已校验第三轮、08:35 与 08:40 的全部非空字段，08:41 单分钟补查的收盘价与判分也一致。两所 08:45 均观望。尚未到期的值保持空白。

### 08:50 快照

币安 08:00 复核通过的多，从 08:01 开盘 45,755.0 至 08:46 收盘 46,168.0，满 45 分钟方向正确。[08:50 快照](journal/20261219T0050Z.csv)仍为历史回填。旧字段均已逐条核对。

### 08:56 到期核对

[08:55 两所快照](journal/20261219T0055Z.csv)已补齐。[08:56 已收盘的币安分钟线](https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m&endTime=1797641759999&limit=1)为 46,182.0。从 07:56 的 45,760.0 算满 60 分钟，原始做多判对。后半小时从 08:26 开盘 45,713.3 开始算也判对。[独立判分](due/bn0856.csv)保留在单分钟补查目录。由 08:55 快照和对应的 .json.gz 通过 due.py 复算。后续每份完整快照校对该目录所有已到期字段。

## 09:00 开始使用重查序列

**此前 08:56 初值 46,182.0 已被后续一分钟收盘 46,184.5 修订。** 原判断、后段方向和各自正确性均未改变。早期存档保持原样。08:40 的原记录价格也从 46,159.7 修订为 46,161.5。当时为观望，上一份 792 行快照中只有这一处非空记录值不同。早先同一请求的分钟聚合与五分钟线即使相同，也可能同时处于修订中。

09:00 第一轮币安返回的一分钟和五分钟收盘分别为 46,240.5 和 46,238.6，聚合校验报错，原合并已中止。保存[第一次响应](revisions/early0100/sources.csv)和[重试](revisions/second0100/sources.csv)。另以 75 和 60 分钟的窗口重读两个市场，所有重叠原始行一致，分钟聚合与五分钟成交线一致。将重查版单独存放在 [settled](settled)，旧版继续复算但不追加。[修订列表](revisions/changes.csv)记录所有原始行变化，08:41 的修订未改收盘价。未覆盖旧数据，未读取其他实验。所有历史方向和已判定对错均未改变。

[首个观察时点](settled/journal/20261219T0100Z.csv)为 09:00，北京时间。币安和 OKX 均为观望。样本数为零，尚无方向正确率可报。观察期的触发规则和评分不变，保留每次采集的实际边界，不把重新采集算作提前发信。后续只用下方修订后的流程。

### 09:01 最后一项补查

08:00 复核的多从 08:01 开盘 45,755.0 到 09:01 收盘 46,397.5，60 分钟判对。币安公开一分钟线两次查询 [1 根](https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m&endTime=1797642059999&limit=1) 与 [6 根](https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m&endTime=1797642059999&limit=6) 末条一致，之前五条也与 09:00 版本一致。[判分](settled/due/bn0901.csv)仍为观察期前的旧信号，未加入 30 天统计。

### 新流程

以下替代上文的旧追加步骤，旧命令只用于还原早先版本。已冻结的记录不删除。新目录第一次重建包含 09:00 的时点。常规追加至少等 90 秒，用两个不同范围读取包含过往 15 分钟的重叠区，逐字段比较、检查已闭合状态及分钟聚合，再用旧参数重放，逐行比对所有非空历史字段和已独立判分的分钟收盘。核验前只写工作目录。失败时留在工作目录中复查，不能把修订悄悄覆盖到旧序列。双重查询仍无法保证今后交易所完全不会再修订。严禁用观望判断作命中。

```bash
set -eu
sha256sum --quiet -c SETTLED.sha256
python -B reconcile.py "$w/changes.csv"
cmp revisions/changes.csv "$w/changes.csv"
python -B journal.py "$w/history" settled/snapshots "$w/rechecked" settled
diff -qr settled/journal "$w/rechecked"
python -B due.py settled/journal/20261219T0100Z.csv settled/due/bn0901.json.gz "$w/0901.csv"
cmp "$w/0901.csv" settled/due/bn0901.csv
```

在后续会话有新收盘时间时，用尚不存在的工作目录执行以下步骤，检查后提交。相同时间戳不重复追加。脚本不连接交易账户。

```bash
stamp=$(( ( $(date -u +%s) - 90 ) / 300 * 300 ))
name=$(date -u -d "@$stamp" +%Y%m%dT%H%MZ)
python -B checked_snapshot.py "$w/history" "$w/stage-$name" "$name"
sha256sum settled/{snapshots,confirm}/"$name"/* settled/journal/"$name.csv" >> SETTLED.sha256
sha256sum --quiet -c SETTLED.sha256
```

### 09:05 新流程接续

[最新快照](settled/journal/20261219T0105Z.csv)在收盘 90 秒以上采集。两所分别取最新 5 分钟和重叠 20 分钟，逐字段一致。09:00 的 794 行和 09:01 的单分钟到期判断均复算一致。09:00、09:05 两所均为观望，观察期目前共四个交易所时点，零条方向判断。不能把早间 25 条历史方向合并到前瞻计分。
