# F20 复核和交接

在本目录运行。保留 Python 断言，使用 Python 3.12、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、scikit-learn 1.8.0。可选绘图使用 Matplotlib 3.10.8 和 Noto Sans CJK 字体。每一步以仓库已锁定的文件为输入，输出到空目录，与仓库副本逐一比对。不会连接交易账户。

## 核对研究数据与清单

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
for f in *.sha256; do sha256sum --quiet -c "$f"; done
d=$(mktemp -d)
mkdir "$d/upstream"
python -B ../oi-selection/audit_market.py "$d/upstream/markets.csv"
python -B ../oi-selection/audit_select.py "$d/upstream"
for k in markets heads; do diff -q "../oi-selection/audit/$k.csv" "$d/upstream/$k.csv"; done
python -B test_select.py
python -B select20.py "$d/locked"
python -B minute.py "$d/secondary"
python -B audit_clock.py "$d/clock_check.csv"
python -B calendar20.py "$d/calendar_check"
for k in locked secondary calendar_check; do diff -rq "$k" "$d/$k"; done
diff -q clock_check.csv "$d/clock_check.csv"
```

上游行情复核按时间重建训练、校准和评估段的形态、持仓量与账户比滞后、方向标签，验证两个逻辑回归头的最优性条件。本轮另用标量打分、双端队列逐日更新、逐条先到判断重新核对入选名单和 600 行汇总、180 行交集分组。门槛表里的 *_max 只在翌日进入过去 90 天序列，当天唯一可用阈值见 *_cut。无候选日记负无穷，阈值无法建立时正无穷表示静默。

## 送达后的方向复算

```bash
python -B test_receipt.py
python -B arrival.py "$d/results"
diff -rq results "$d/results"
python -B verify_delivery.py "$d/delivery_check.csv"
diff -q delivery_check.csv "$d/delivery_check.csv"
python -B plot20.py "$d/blocks.png"
```

* [聚合成交主清单](trades/sources.csv)和[价量对照新增清单](price_trades/sources.csv)按 UTC 日列原始 URL、官方 SHA-256 和抽取次数。两个清单同日时校验哈希一致。同一个时点只抽取一次。沿用上轮已核实的[原始相邻记录](../usdc-clock/reference/prints.csv)，这些日期对应的来源哈希也在主清单中。
* 公开聚合成交用 CSV 解析和字节二分法交叉核验。时间戳为 UTC 毫秒，价格是整数，除以 10,000 还原为 USDT。第一个端点为模拟送达，第二个端点为送达后 900 秒。每个端点独立找第一笔，验证前笔早于目标且两条记录编号相邻。两端都在 5 秒内、同分钟、价格落在交易所相应分钟范围内才可判向。不可核价的记录保留在总分母中，另报可核价子集。对照测试中的合成输入只检验代码边界。
* [逐条主账本](results/ledger.csv)和[逐条对照账本](results/price_ledger.csv)每次提醒有两条延迟情景，统计主项只取 delay=89。时间段 year 为起测段代号，1222 是 2026-12-16 至 22 日。side 为 1、−1，分别指多、空，汇总的 0 表示合计。entry_wait、exit_wait 是等待首笔公开聚合成交的毫秒数。右端现金流为资金费，不设仓位。每条按方向毛幅减去资金支出，再减单边成本乘以（1＋末价/首价），费用单位为基点。资金费取首笔后至末笔止的本合约结算，缺标记价用对应收盘价折算，沿用上游资金费核验。
* 七日块重抽保留相同时点配对，区间仅描述历史不确定性。独立脚本重查分钟边界、逐笔时间、两种延迟、方向、资金费、汇总、对照与重抽结果。独立代码复算使用相同历史，没有把它算作新增前瞻证据。

## 可选的联网源档核验

归档较大，以下操作只缓存所需相邻成交和摘要。若要重新核验上轮继承时点对应的原始日档，可先运行上轮的 fetch_reference.py。官方 ZIP 和 CHECKSUM 通过 curl 公开读取。

```bash
python -B ../usdc-clock/fetch_reference.py "$d/prior"
diff -rq ../usdc-clock/reference "$d/prior"
python -B trade_data.py "$d/cache" "$d/trades"
python -B price_data.py "$d/control_cache" "$d/price_trades"
for k in trades price_trades; do diff -rq "$k" "$d/$k"; done
```
