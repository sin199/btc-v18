# V21 第六轮 · 复算和接手

[中文报告](report.md) · [双所合并复盘](review.csv) · [盈亏分布图](losses.png) · [预定检验](plan.md) · [输入核对](data.md)

双所同向策略未通过预设检验。结论只限离线回放，无实盘订单、提醒或线上策略修改。方案提交 5ae64d1，主统计和独立区间实现 0bc4e11，主结果 b780692，复核 18f3dca。逐笔中文表和分年拆解在评分后补充。

## 离线复算

在本目录执行，保留断言。使用 Python 3.12.14、NumPy 2.3.5、pandas 2.2.3 与 GNU sha256sum。无需密钥和网络。回放和复核还会递归校验第五轮及第三轮归档。

```bash
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c INPUTS.sha256
set -eu
out=$(mktemp -d)
echo "$out"
python3 -B -W error -m unittest discover
python3 -B -W error replay6.py --output "$out/results"
python3 -B -W error score6.py --results "$out/results"
python3 -B -W error verify6.py --results "$out/results" --output "$out/checks"
python3 -B -W error review6.py --results "$out/results" --output "$out/review.csv"
python3 -B -W error breakdown6.py --results "$out/results" --output "$out/breakdown.csv"
diff -rq results "$out/results"
diff -rq checks "$out/checks"
cmp review.csv "$out/review.csv"
cmp breakdown.csv "$out/breakdown.csv"
```

可选图表依赖 Matplotlib 3.10.8 和 Noto Sans CJK JP。字体和软件版本变动可能导致图片字节不同。

```bash
MPLCONFIGDIR="$out/mpl" python3 -B -W error chart6.py --source "$out/breakdown.csv" --intervals "$out/results/intervals.csv" --output "$out/losses.png"
```

重新取公开历史数据时才需要网络。使用同一新目录，若交易所修订，请比对 [sources.csv](inputs/sources.csv) 和 [closes.csv](inputs/closes.csv)，保留已有归档。

```bash
python3 -B -W error collect6.py --cache "$out/cache" --output "$out/inputs"
diff -rq inputs "$out/inputs"
```

## 字段

- [决策网格](results/decisions.csv.gz)按 t 唯一，单位 UTC 毫秒。bn、by 为币安和 Bybit。[单所状态](states6.md)中的 trend 表示四小时趋势，tilt 表示相对费率支持方向，side 表示两者一致的单所方向。方向为 1 多、−1 空、0 无信号。
- [跨所分类](agreement6.md)后的 consensus 只在 agree 组有方向。无前缀的 side 是研究用模拟方向，允许对照组单所发信。不同组不可加总当成同向策略的收益。
- [逐笔账本](results/trades.csv.gz)按 t、hours、venue 唯一。period 为 early 较早段、main 主期。window 为 open（08 或 16 时至下一结算点）、other（零点至 08 时）、day（零点至次日零点）。day 和 other 的入场相同，持有窗口与其他实验重叠，独立评分。skip 为观望，missing 表示没有成交报价。[结算](settle6.md)中 net 仅扣交易费滑，funded、stress_funded、delay_funded 均计资金费。
- [汇总](results/summary.csv)按有方向的四类信号分别统计。[差异](results/contrasts.csv)中的 gap_bp 为同向减分歧的每笔均值差，loss_gap 则为分歧减同向的大额亏损率差，单位是比例。skip_split_bp 是完全放弃分歧交易相对全部执行分歧交易的净额变化，未年化、未复投。[配对明细](results/cells.csv)按年份、时钟和方向加权，只纳入两组都有样本的层。
- [复盘](review.csv)每条合并两所价格与损益，保留 1,090 个有观察方向的时点和持仓窗口组合。筛主检验请取主段、08 或 16 时起 8 小时，在双所同向与同趋势费率反向之间比较。[分类贡献](breakdown.csv)仅拆解这两组，不用于选择方向。

## 复核

[独立审计](audit6.py)重建四小时线、指标、滞后 93 次资金费窗口、两所方向及交易成本。 [总复核](verify6.py)覆盖 7,167 个双所时点，76 次截断重跑，19,112 条情景记录、2,180 笔模拟成交和 3,264 次资金费计算。没有缺失成交。2023-11-10 对应无量时点两所均未发信。 [计数](checks/counts.csv)中的 2,392 次近似结算含两种持仓窗口重复使用的结算点，不是唯一时间戳数。

复核还比较第五轮日界判定与原生信号成交、50 个争议报价的[替换影响](checks/sensitivity.csv)，以及按同年、时钟和方向重算的匹配差。 [独立统计](verify_stats6.py)以日累计前缀和复算 28 天循环块，核对[逐日抽样实现](score6.py)的三个区间。重跑时保持同一个种子 2106 和日历顺序。
