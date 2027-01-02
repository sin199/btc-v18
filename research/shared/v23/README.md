# V23 BTC 永续统一模型

[B14 盘整突破复盘](https://btc-v23-trade-desk.daring-stoat-1533.chatgpt.site/research.html) · [提前入场检验](onset/box/b14/README.md) · [每轮看板交付](onset/box/b14/dashboard/README.md) · 验证未通过，保留原实时信号。

[免登录方向复核页](https://btc-v23-review.daring-stoat-1533.chatgpt.site) · [S10 现货与永续对照](s10/README.md) · [C11 延续与反转](s10/c11/README.md) · 只读走势、方向失效原因和同点计分，候选未通过。

[V23 研究协作与自动检查](workflow/README.md) · [目标](workflow/project-goals.md) · [实测与复核](workflow/RESULTS.md)

[GitHub 接续索引 · 38 条原研究分支与每轮提交](PROGRESS.md)

[突破事件均衡排序与主动量复核](event-rank/README.md) · 检查可入场机会、费后稳定性、主动量覆盖和分时额度。

[独立突破提前预警复核](early-event/README.md) · 对照同一事件的有效入场与提前量，逐步核查评分、方向和发信门槛。

[等待确认与分钟入场核验](confirm-entry/README.md) · 原信号方向固定，T+10 确认及 T+6～8 分钟窗口均未达到复验门槛。

**[免登录实时观察页](https://btc-v23-live.daring-stoat-1533.chatgpt.site/)** · 币安与 OKX 闭合行情、冻结 V23 评分、条件价带和开盘核验。[网页源码与验证](supervised/live/README.md)

## 最新前瞻结果

**[V23 D4 · 延续或反转的前瞻核验](d4/stage/README.md)** 于北京时间 2026-12-25 20:30 开始。D1 至 D4 共享一笔 OKX BTC 永续成交，按实际研究签发毫秒核对 30、45、60 分钟。单列上涨、下跌识别率与强信号覆盖。[预先登记](d4/PLAN.md) · [首批原件](https://github.com/sin199/btc-v18/commit/e8da606c87afe67ae71cd2074eb3b80c982a5151)。

**V23 D3 尚无可依赖的未来方向优势。** 北京时间 2026-12-25 09:10 至 13:05 签发的 48 组 OKX BTC 永续判断全部在到期前存证，144 个终点均已核验。D3 在 30、45、60 分钟分别为 19/48、23/48、20/48，全部低于同一笔起点的 D1、D2。较早的 30 分钟领先没有保持。重叠窗口不能当独立样本，不据此切换线上版本。

[直接看三个版本的结果](paired/confirmation/README.md) · [离线核验页](paired/comparison/files/V23.html?raw=true) · [Excel](paired/comparison/files/V23.xlsx?raw=true) · [CSV](paired/comparison/files/V23.csv?raw=true) · [证据与口径](paired/EVIDENCE.md)

**[V23 D2 与 D1 同刻前瞻](paired/README.md)** · 真实签发后 30、45、60 分钟同所逐笔验证。[12 月 21 日 D1 两组原件复核](d1-audit/README.md) · [15 分钟反转空头专题与验收](https://github.com/sin199/btc-v18/tree/bfaaa867da6cd04e816fbbd700320722f1a7c697/research/shared/v23/short-stability)。

**[V23 D1 未来方向观察](forward/README.md)** · [前瞻看板](forward/V23-D1.html?raw=true) · 按实际发出后的 30、45、60 分钟方向计分，未到期单列。

**[V23 提前方向与条件入场训练](supervised/README.md)** · [双所训练看板](supervised/results/V23-training.html?raw=true) · [逐条记录](supervised/results/calls.csv)。90 天验收中，两所入场率提高，扣费仍为负。下方保留首版的五模块模拟与退出对照。

打开 [V23 历史回放](results/V23.html?raw=true)，选择币安或 OKX，再切换持有到期、固定止盈止损和分批跟踪。逐笔视图显示信号时间、入场、初始失效价、1R 和 2R 目标、出场时间和扣费后的模拟净额。下载 HTML 后可离线打开。

## 首轮结果

| 同一批入场与不同退出 | 币安 26 笔 | OKX 28 笔 |
|---|---:|---:|
| 固定到期净额 | +159.27 USDT | +169.10 USDT |
| 固定到期剔除各自最佳两个 UTC 日 | −39.74 USDT | −30.95 USDT |
| 结构止损、2R 止盈 | −43.42 USDT | −46.22 USDT |
| 1R 分批、余仓移动止损 | −48.72 USDT | −54.52 USDT |

**首版完成模拟验证，暂无足够证据升级开仓规则。** 短线 19 / 21 笔，三种退出均为负。趋势每所只有 7 笔，均为空单。两所最大的赢家都是北京时间 12 月 5 日零点信号，固定到期分别赚 +108.63 / +108.85 USDT。去掉表现最好的两个 UTC 交易日，全组转负。币安固定到期的最大已平仓回撤为 57.23 USDT，OKX 为 62.27 USDT。分批跟踪的对应回撤为 48.72 / 54.52 USDT，同时削弱了这段下跌的收益。

| 预警比较 | 币安 提前命中 / 提醒 | OKX 提前命中 / 提醒 |
|---|---:|---:|
| V23 方向中性预警 | 6 / 151 | 7 / 150 |
| 过去一小时波动基准 | 6 / 163 | 6 / 163 |
| V18 同上限并采用方向中性计分 | 8 / 137 | 7 / 137 |
| V19 同上限并采用方向中性计分 | 8 / 137 | 11 / 136 |

每所每天最多发三条，相邻提醒至少隔六根。各方法实际提醒数不同，提前以收到后距首波至少十分钟计。同一批 V23 短线预警上，按每个机会计、观望记零，V23 方向费后均值为 −12.46 / −13.41 bp，过去一小时顺势基准为 −11.35 / −12.80 bp。V15 与这批时点仅重叠 8 / 4 条。原版 V15 至 V22 使用可用历史发信记录作参照，绝对信号数量与持有期见旧版汇总。

## 五个模块共用一套记录

| 模块 | 规则 | 源码 |
|---|---|---|
| 市场状态 | 四小时 EMA20/50/200 排列、DI 与 ADX，完整收盘才更新 | [regime.py](regime.py) |
| 异动候选 | 方向中性的波动代理，过去 28 天滚动门槛与独立频控 | [opportunity.py](opportunity.py) |
| 多空方向 | 15 分钟走势与一小时区间位置同向才给方向 | [direction.py](direction.py) |
| 入场与失效 | 最近 15 分钟高低定结构失效价，检查成本、等待期触线和追价 | [entry.py](entry.py) |
| 退出与风险 | 初始止损、1R 分批、2R 目标和逐根收紧止损，按各次成交结算 | [exits.py](exits.py) |

到期时间以信号收盘为起点。短线在第 60 分钟到期，趋势在第 480 分钟到期。T+5 模拟成交，因此最长实际持有 55 / 475 分钟。方向、机会和失效价在 T 时可知，账本里 `action` 和 `why` 还会记录后续撮合结果。每所只有一个仓位，锁定共同入场和占用期，以便比较退出。10 USDT 是按初始止损及压力成本估算的仓位预算。固定到期对照无硬止损，两所最差单笔分别亏 11.81 和 11.76 USDT，执行止损也可能因跳空超出预算。

波动分衡量行情幅度，当前没有经过前瞻校准的费后预期收益数字。账本按本所费率结算，OKX 结算标记价缺失时用上一根标记收盘估算。样本为既有最后 90 个 UTC 开盘日，尾部预留八小时完整结算。两所是同一 BTC 行情，不能视为独立成功。首版阈值和退出规则见 [冻结预案](PLAN.md)。

## 文件与复现

[按市场分组净额和压力](results/summary.csv) · [预警对照](results/alerts.csv) · [方向对照](results/direction.csv) · [V15 至 V22 原信号](results/legacy.csv) · [完整决策 CSV 压缩包](results/decisions.csv.gz) · [逐笔](results/trades.csv) · [各次出场](results/fills.csv)

使用仓库的 NumPy、pandas 版本，从仓库根执行。指定新目录可核对输出并保留历史归档。

```bash
python3 -B research/shared/v23/replay.py --output /tmp/v23-replay
python3 -B research/shared/v23/verify.py --output /tmp/v23-replay
```

验收核对两所的因果截断、单仓占用期、同根与跳空出场顺序，以及逐笔资金费和压力现金流。下一次前瞻观察可先并列记录 V19 与波动基准，再在同一批未参与调参的机会中比较费后方向和入场。保留短线与八小时趋势各自的到期对照。
