# V21 第五轮 · 固定期限方向复核

[中文报告](report.md) · [344 笔交易对照](transfer/review.csv) · [集中度图](concentration.png) · [事前方案](plan.md) · [评分后的跨所补查](transfer.md)

预定候选未通过。研究范围限历史行情与纸面回放，不含账户、交易或提醒接口。共享分支起点 c44e69f，预案 8f7b672，登记的统计和复核代码 8f311a9，主结果 3f12c03。跨所补查另行记录，未改变主检验。

## 复算

在本目录执行，保持 Python 断言开启。使用 Python 3.12.14、NumPy 2.3.5、pandas 2.2.3 和 GNU sha256sum。复用文件由 [INPUTS.sha256](INPUTS.sha256) 固定，同时核对第三轮输入。所有核心步骤可离线执行，重跑到新目录，逐文件比较。

```bash
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c INPUTS.sha256
set -eu
out=$(mktemp -d)
echo "$out"
python3 -B -W error -m unittest discover
python3 -B -W error replay5.py --output "$out/results"
python3 -B -W error score5.py --results "$out/results"
python3 -B -W error verify5.py --results "$out/results" --output "$out/checks.csv"
python3 -B -W error transfer5.py --results "$out/results" --output "$out/transfer"
diff -rq results "$out/results"
diff -rq transfer "$out/transfer"
cmp checks.csv "$out/checks.csv"
```

可选绘图使用 Matplotlib 3.10.8 和 Noto Sans CJK JP。字体环境变动可能改变图片文件。

```bash
MPLCONFIGDIR="$out/mpl" python3 -B -W error chart5.py --results "$out/results" --output "$out/concentration.png"
```

如需重取 Bybit 公开历史数据，可沿用上面的新目录。出现差异时对照[来源](inputs/sources.csv)和[异常说明](data.md)，保留既有输入。脚本校验时钟、报价和预热量差。

```bash
python3 -B -W error bybit5.py --cache "$out/cache" --output "$out/inputs"
diff -rq inputs "$out/inputs"
```

## 文件与字段

- [趋势](trend5.md)和[资金费](funding5.md)只使用决策时点可见信息。[每日决策](results/decisions.csv.gz)的唯一键是 venue、t，t 为 UTC 零点毫秒时间戳。trend 为价格趋势，tilt 为相对费率方向，side 为主规则方向。1 多，−1 空，0 观望。why 表示最终筛选原因。
- [逐日账本](results/trades.csv.gz)再按 model 区分。Signal 为主规则，Trend 只看趋势，Carry 只看相对费率，Reverse 保留同一天反向，Delay 额外等待 5 分钟，Long 为每日做多。各组各自持仓，不能叠加计算实盘收益。status 的 skip 是主动观望，按日计零。missing 是无法定价，单列。字段含义见[结算说明](settle5.md)。
- [汇总](results/summary.csv)中的 trade_bp 是含资金费的每成交均值，day_bp 的分母为可核算的日历日，net 只扣交易费滑，funding 正号表示收取。压力结果 stress_bp 已含资金费。period 的 early 是较早币安，binance 与 bybit 为同期主段。[细分](results/details.csv)中 side 行仅包括对应方向的入选日。
- [等频池](results/cells.csv)按季度和趋势方向决定对照权重。[每日序列](results/daily.csv)有实际收益 pnl、对照期望 expected 和差额 gap。[归因](results/effects.csv)将相对收益分为价格、费滑及资金费。[区间](results/intervals.csv)使用同一组日期重抽，两个市场各自判断。
- [跨所对照](transfer/paths.csv)使用同一来源的原始日期和方向，按另一所行情重算。[重叠表](transfer/overlap.csv)的 cause=all 是该组总数，其余是明细，不能相加重复计数。[集中度](transfer/sensitivity.csv)包括两所同向子组的事后检查。

## 独立核验

[账本复核](check5.py)按时间戳重新合成四小时线，用另一种递推实现更新指标，按 93 个结算点直接取数，展开成本公式并核算三次资金费。[前缀测试](verify5.py)在 57 个截断时点重跑，删除未来行情和 T 当次及以后费率。核验覆盖 4,260 个交易所日、25,560 条情景记录、10,335 笔模拟成交和 31,005 次结算计算。[核验表](checks.csv)包含重复对照的模拟，主规则为 344 笔。

[独立统计](verify_stats5.py)重新构建分组权重，使用循环前缀和重算全部四项区间，与[主统计](score5.py)逐日抽样比较。额外检查跨所四格中每一笔的原方向与相反方向现金流恒等式。未观测的真实冲击成本和结算标记价误差无法由这些一致性检查消除。
