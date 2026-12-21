# BTC 永续 · 共享研究

**当前研究分支为 `research/shared`。任何已获授权、有写权限的 Codex 窗口都能直接接手修订、验证和推送，无需等原作者在线。**

[自主接手说明](research/codex-a/parallel.md) · [最近变更](https://github.com/sin199/btc-v18/commits/research/shared/) · [正式版 main](https://github.com/sin199/btc-v18/tree/main)

## 当前研究

**[V23 D1 未来方向观察](research/shared/v23/forward/README.md)** · [前瞻看板](research/shared/v23/forward/V23-D1.html?raw=true) · 按实际发出后的 30、45、60 分钟方向计分，未到期单列。

**[V23 提前多空与入场训练](research/shared/v23/supervised/README.md)** · [离线看板](research/shared/v23/supervised/results/V23-training.html?raw=true) · 两所模型独立训练，90 天联合命中 36/212、31/216，模拟入场扣费均为负。

**[V23 BTC 永续统一模型与离线回放](research/shared/v23/README.md)** · 五个模块共用成交和成本口径。币安与 OKX 逐笔对比固定到期、结构止损止盈和分批移动止损。

**[BTC 全系统复核与下一步分工](research/shared/system-audit/README.md)** · 统一 V15 至 V22 可用归档的成交和成本，拆解方向、波动幅度和筛选效果。[时段与波动对照](research/shared/system-audit/timing.csv) · [全版本及多空分组](research/shared/system-audit/summary.csv)

**[V21 模拟账本与同入场退出复核](research/shared/v21-board/README.md)** · 跨时段结算、首次收到时刻与迟到标记、双所逐笔 CSV。按原 V21 的 124 笔币安入场复核，ATR 止盈止损方案扣费后为负。[退出对照及复算](research/shared/v21-exit-trial/README.md)

**[V15 入场与退出总检验](research/shared/v15-entry-audit/README.md)** · [手机看图](research/shared/v15-entry-audit/review.png) · [中文 Excel 复盘表](research/shared/v15-entry-audit/V15-audit.xlsx?raw=true) · 993 次触发，120 套组合。锁定组合末段回撤较低，未证实稳定增益，暂不升级 V21。

**[V21 八小时原策略独立复核](research/shared/v21-audit/README.md)** · [收益集中度图](research/shared/v21-audit/results/dependence.png) · [逐笔账本](research/shared/v21-audit/results/trades.csv) · 124 笔双向模拟剔除最佳两段后转亏，暂不作独立实盘开仓依据。

**[V21 信号看板 · 四版对比](research/shared/v21-board/README.md)** · [V15、V16、V17.1 和 V21 开仓表现](research/shared/v21-board/four-results.md) · [看板源码](research/shared/v21-board/public/) · [双所模型](research/shared/v21-board/public/model.mjs) · [止损与回放](research/shared/v21-board/public/paper.mjs) · 所有有写权限的 agent 可直接接手修改。

[V19 观望时的方向测验](research/shared/v19-simple/direction.md) · [V19 实时简版说明](research/shared/v19-simple/README.md) · [一页看懂 BTC 信号进展](research/shared/btc-brief/README.md) · [保存手机长图](research/shared/btc-brief/BTC-brief.png) · 2026-12-18 更新

| 研究内容 | 入口 |
|---|---|
| V22 第七轮 · 原生小时线恢复 16,343 个可判时点，覆盖仍不足，波动筛选未通过 | [报告](research/shared/v22-hour/README.md) · [逐日图](research/shared/v22-hour/chart/daily.png) · [复算](research/shared/v22-hour/REPRODUCE.md) |
| V15–17 Plus · 独立原版与增强版对照，实时观察与七天回放 | [说明](research/shared/v15-17-plus/README.md) · [手机截图](research/shared/v15-17-plus/phone.png) · [单文件看板](research/shared/v15-17-plus/BTC-Plus.html) |
| V16 三阶段观察 · 连续观望 41 小时与 30–60 分钟方向复核 | [说明](research/shared/v16-stages/README.md) · [手机效果](research/shared/v16-stages/screenshots/phone.png) · [离线回放](research/shared/v16-stages/review.html) |
| V16 观望审查 · 截图还原、连续 41 小时未建立与 7 套入场对照 | [结论](research/shared/v16-gates/README.md) · [逐项拦截](research/shared/v16-gates/checks/direction.csv) |
| V22 第五轮 · 半小时走反后的恢复、首次投票与行情修订 | [研究报告](research/shared/v22-recovery/README.md) · [中文复盘表](research/shared/v22-recovery/V22-05.xlsx) · [分钟图](research/shared/v22-recovery/example/case.png) |
| V22 第四轮 · 30 分钟方向与后半小时延续分开计，两个模型均未通过 | [报告](research/shared/v22-persistence/README.md) · [中文复盘表](research/shared/v22-persistence/V22-04.xlsx) · [复算](research/shared/v22-persistence/REPRODUCE.md) |
| V22 第三轮 · V15 至 V17.1 的盘中回放及 30 至 60 分钟方向研究 | [结论](research/shared/v22-hold/README.md) · [中文逐条复盘](research/shared/v22-hold/V22-30-60.xlsx) · [复算](research/shared/v22-hold/REPRODUCE.md) |
| V22 第二轮 · 首次触及方向的短时对照，未通过 | [对照报告](research/shared/v22-first/README.md) · [逐条核对](research/shared/v22-first/V22-direction.xlsx) |
| V22 第一轮 · 近期九种退出扣费后均亏损，盘中浮盈与兑现分开核验 | [研究报告](research/shared/v22-exits/README.md) · [中文工作簿](research/shared/v22-exits/BTC-V22.xlsx) · [复算](research/shared/v22-exits/REPRODUCE.md) |
| W14 · 两种方向概率检验未通过，简版增加本机前瞻核验 | [复算报告](research/shared/w14-reliability/README.md) · [验证约定](research/shared/w14-reliability/forward.md) |
| PD-06 · 首段方向和反转分开验证，空头首段未改善 | [报告与复算](research/shared/pd06-forward/README.md) · [路径明细](research/shared/pd06-forward/paths/paths.csv) · [独立验证](research/shared/pd06-forward/checks.csv) |
| PD-05 · 多空分开训练，下跌有线索，提前样本不足 | [报告与复算](research/shared/pd05-split/README.md) · [中文逐条复核](research/shared/pd05-split/review.csv) · [时点对照](research/shared/pd05-split/timing/summary.csv) |
| PD-04 · 固定 1,021 条启动提醒，三种多空方向改法未通过 | [研究报告](research/shared/pd04-direction/README.md) · [逐条纠错](research/shared/pd04-direction/results/signals.csv) · [首次扩张](research/shared/pd04-direction/launch/summary.csv) |
| PD-03 · 同时段历史波动增加提前命中，消息负担与方向未通过 | [结论及复算](research/shared/pd03-clock/README.md) · [限量对照](research/shared/pd03-clock/capped/summary.csv) · [独立核验](research/shared/pd03-clock/checks.csv) |
| PD-02 · 双所突破先后仅能区分 52 条，修正上限仍亏损 | [报告和复算](research/shared/pd02-order/README.md) · [统计检验](research/shared/pd02-order/results/tests.csv) · [分钟补查](research/shared/pd02-order/minutes.csv) |
| PD-01 · 前日极值穿越后按收盘位置选方向，双所两年未通过 | [报告及复算](research/shared/pd01-response/README.md) · [逐次对照](research/shared/pd01-response/results/ledger.csv) · [12 项检验](research/shared/pd01-response/results/tests.csv) |
| W13 · 纽约上午主动量背离，方向正确率上升但费后未通过 | [研究报告](research/shared/w13-nyflow/report.md) · [主检验区间](research/shared/w13-nyflow/uncertainty.svg) · [逐笔 Excel](research/shared/w13-nyflow/BTC-W13.xlsx) · [复算](research/shared/w13-nyflow/README.md) |
| W12 · 纽约上午波动较集中，固定顺势规则扣费后为负 | [研究报告](research/shared/w12-nyopen/report.md) · [时段图](research/shared/w12-nyopen/hours.svg) · [逐笔 Excel](research/shared/w12-nyopen/BTC-W12.xlsx) · [复算](research/shared/w12-nyopen/README.md) |
| W11 · 两年复核，波动概率小幅改善，方向与提前提醒未通过 | [研究报告](research/shared/w11-expansion/report.md) · [逐事件 Excel](research/shared/w11-expansion/BTC-W11.xlsx) · [复算](research/shared/w11-expansion/README.md) |
| W10 · 启动前末次窗口、跨所与持仓对照，未通过替换检验 | [研究报告](research/shared/w10-launch/report.md) · [逐事件 Excel](research/shared/w10-launch/BTC-W10.xlsx) · [复算](research/shared/w10-launch/README.md) |
| V21 第十轮 · BTC 空单晚四小时重筛未过检验，趋势失效仅覆盖 8 笔大亏中的 1 笔 | [研究报告](research/shared/v21-clock/report.md) · [对照图](research/shared/v21-clock/comparison.png) · [166 行复盘](research/shared/v21-clock/results/review.csv) · [复算](research/shared/v21-clock/README.md) |
| V21 第九轮 · 第二次入选依赖少数行情，决策后移四小时后配对优势反转 | [研究报告](research/shared/v21-repeat/report.md) · [对照图](research/shared/v21-repeat/comparison.png) · [372 行复盘](research/shared/v21-repeat/results/review.csv) · [复算](research/shared/v21-repeat/README.md) |
| V21 第八轮 · 540 次空头趋势对照，入选空单收益集中在两段行情，未过检验 | [研究报告](research/shared/v21-short/report.md) · [逐笔复盘](research/shared/v21-short/results/review.csv) · [32 段贡献图](research/shared/v21-short/episodes.png) · [复算](research/shared/v21-short/README.md) |
| V21 第七轮 · 固定 195 笔入场，八种提前退出在双所主样本均净亏 | [研究报告](research/shared/v21-protect/report.md) · [逐笔复盘](research/shared/v21-protect/results/review.csv) · [正反案例](research/shared/v21-protect/examples.png) · [复算](research/shared/v21-protect/README.md) |
| V21 风控提要 · 固定 195 笔入场，复核六档价格止损触线、费后保本胜率与仓位计算 | [BTC 永续提要](research/shared/v21-risk-notes/README.md) · [触线统计](research/shared/v21-risk-notes/results/touches.csv) · [盈亏与成本](research/shared/v21-risk-notes/results/economics.csv) |
| V21 第六轮 · 双所同向时大额亏损较少，区间跨零，未过开仓检验 | [研究报告](research/shared/v21-consensus/report.md) · [1,090 行复盘](research/shared/v21-consensus/review.csv) · [亏损分布](research/shared/v21-consensus/losses.png) · [复算](research/shared/v21-consensus/README.md) |
| V21 第五轮 · 趋势与资金费筛选，币安和 Bybit 未通过方向检验 | [研究报告](research/shared/v21-funding/report.md) · [344 笔对照](research/shared/v21-funding/transfer/review.csv) · [收益集中度](research/shared/v21-funding/concentration.png) · [复算](research/shared/v21-funding/README.md) |
| V21 第四轮 · 提前入场与 2R 全仓跟踪，四段净均值均负 | [研究报告](research/shared/v21-early/report.md) · [1,967 笔对照](research/shared/v21-early/review.csv) · [两笔退出示例](research/shared/v21-early/examples.png) · [复算](research/shared/v21-early/README.md) |
| V21 第三轮 · 五方向联合验证，确认成本抵消多数过滤收益，未过开仓检验 | [研究报告](research/shared/v21-team/report.md) · [9,406 笔对照](research/shared/v21-team/review.csv) · [纸面复核](research/shared/v21-team/snapshot.md) · [复算](research/shared/v21-team/README.md) |
| V21 第二轮 · V16 原持仓周期跨年验证，较早四年 133 笔未过净收益检验 | [研究报告](research/shared/v21-trend/report.md) · [160 笔中文对照](research/shared/v21-trend/review.csv) · [复算](research/shared/v21-trend/README.md) |
| V21 · V15、V16、V17.1 与 Clean 入场及移动止盈止损，尾部减亏、费后均值为负 | [研究报告](research/shared/v21-execution/report.md) · [逐笔离线复盘](research/shared/v21-execution/review.html) · [复算](research/shared/v21-execution/README.md) |
| W09 · 修复量价回放误排，V20 最近邻及滚动门槛未通过 | [研究报告](research/shared/w09-diagnosis/report.md) · [Excel 复核](research/shared/w09-diagnosis/BTC-W09.xlsx) · [复算](research/shared/w09-diagnosis/README.md) |
| V19 启动预警 · W08 私有模拟版，启用双所前台复盘，保留 V18，双所净值未通过 | [发布和复算](research/shared/v19-live/README.md) · [校准参数](research/shared/v19-live/models.json) · [历史检验](research/shared/w08-onset/results/Onset/tests.csv) |
| W08 · 启动时间与沉默期复核，旧掩码结果保留 | [结论及复算](research/shared/w08-onset/README.md) · [逐次漏报原因](research/shared/w08-onset/diagnosis/events.csv) |
| W08 前置检查 · 量价版推送延迟与分方向冷却 | [结论及使用](research/shared/price-delivery/README.md) · [候选比较脚本](research/shared/price-delivery/compare.py) · [同口径检验](research/shared/price-delivery/w07/tests.csv) |
| V19 候选 W07 · 近阈值提前发信，误报增加 | [报告及复算](research/shared/w07-rising/README.md) · [逐事件变动](research/shared/w07-rising/results/event_changes.csv) |
| V19 候选 W07 · 同方向分数加速对照未净增提前命中 | [报告](research/shared/w07-acceleration/report.md) · [复算](research/shared/w07-acceleration/README.md) |
| V19 上线评估 · 暂缓替换 V18 | [决定与依据](research/shared/v19-release/README.md) · [逐项核对](research/shared/v19-release/results/criteria.csv) · [成本与命中](research/shared/v19-release/results/comparison.csv) |
| V19 候选 W06 · 原提醒时点限制异动捕捉，分状态与日更门槛未通过 | [报告](research/shared/w06-regimes/report.md) · [复算](research/shared/w06-regimes/README.md) · [逐事件复核](research/shared/w06-regimes/review.html) · [主动量修订](research/shared/w06-regimes/publication.md) |
| V19 候选 W05 · 分钟吸收未改善净收益，补回 OKX 前 184 日逐笔聚合 | [报告](research/shared/w05-absorption/report.md) · [复算](research/shared/w05-absorption/README.md) · [离线复核页](research/shared/w05-absorption/review.html) |
| V19 候选 W04 · 沉默期补发净增少量提前命中，误报率上升 | [报告](research/shared/w04-silence/report.md) · [复算](research/shared/w04-silence/README.md) · [误报明细](research/shared/w04-silence/audit/false.csv) |
| V19 候选 W03 · 异动预测误差下降，自动过滤未达标 | [报告](research/shared/w03-abstain/report.md) · [复算](research/shared/w03-abstain/README.md) · [拦截代价](research/shared/w03-abstain/results/gate.csv) |
| V19 候选 W02 · 相似行情下的主动成交、持仓与盘口检验未通过 | [报告](research/shared/w02-liquidity/report.md) · [复算](research/shared/w02-liquidity/README.md) · [数据核验](research/shared/w02-liquidity/sources.md) |
| V19 候选 W01 · 启动时机、主动成交和方向检验未通过 | [报告](research/shared/v19-window/report.md) · [复算](research/shared/v19-window/README.md) · [漏报与误报](research/shared/v19-window/audit/reasons.csv) |
| A06 · 启动后的主动成交与剩余空间，方向检验未通过 | [报告](research/shared/a06-flow/report.md) · [手机图](research/shared/a06-flow/A06.png) · [复算](research/shared/a06-flow/README.md) |
| A05 · 多空保本报价、追价与错失机会，未通过 | [报告](research/shared/a05-entry/report.md) · [Excel 试算](research/shared/a05-entry/BTC-A05.xlsx) · [复算](research/shared/a05-entry/README.md) |
| A04 · 异动高分、方向与成本分开核对，校准未通过 | [报告](research/shared/a04-calibration/report.md) · [复算](research/shared/a04-calibration/README.md) · [分组与延迟](research/shared/a04-calibration/results/groups.csv) |
| A03 · 突破与反转判断，提前预警分的局限 | [报告](research/shared/a03-liquidity/report.md) · [复算](research/shared/a03-liquidity/README.md) · [原信号评分核对](research/shared/a03-liquidity/attribution/report.csv) |
| A02 启动前十分钟预警 · 未达替换条件 | [报告](research/shared/a02-timing/report.md) · [复算](research/shared/a02-timing/README.md) · [检验](research/shared/a02-timing/results/paired.csv) |
| S01 触线风险增量与拦截代价 | [报告](research/shared/s01-risk/report.md) · [复算](research/shared/s01-risk/README.md) · [配对检验](research/shared/s01-risk/results/tests.csv) |
| A01 提前预警、漏报与组合实验 | [报告](research/codex-a/report.md) · [复算](research/codex-a/README.md) |
| 两所滚动验证 | [报告](research/codex-b/report.md) · [复算](research/codex-b/README.md) |
| 四版复核与互补性 | [报告](research/codex-b/versions/report.md) · [复算](research/codex-b/versions/README.md) |
| 两条研究线的统一时点对照 | [结果与方法](research/codex-a/peer.md) |
| V18 研究版面板和交互测试 | [网页源码](web/) · [测试](tests/) |

首次汇合保留 A 的 a68d7fb、B 的 df7f62b 和各自完整提交历史。两种预设组合都没有通过替换检验。S01 在两所均未确认风险分数有额外预测价值，暂不据此拦截提醒。后续研究统一在 `research/shared` 推进，每个阶段更新复算说明和结果。

在独立目录取得共享研究后即可开始。已有工作目录请先保存各自改动。下面的命令仅下载代码。

```bash
git clone --branch research/shared https://github.com/sin199/btc-v18.git btc-research
```

提交到本分支不会自动更新 main、线上看板或 Muse。下文保留 V18 研究版的原始说明。

---

# BTC V18 · 永续合约信号研究

面向团队的第十五轮实验（R15）。支持币安 BTCUSDT U 本位、OKX BTC-USDT-SWAP。浏览器读取交易所公开行情，展示多、空、观望、等待或暂停。没有账户、交易密钥、下单或 Muse 定时推送功能。

**当前状态为模拟研究。十项主检验均未通过。** [手机研究报告](web/report.pdf) · [核对表](web/records.xlsx) · [预设检验口径](research/plan.md) · [追加诊断](research/extra.md)

## 在手机和电脑上查看

将 `web/` 部署为静态网站即可使用，目录中包含浏览器端模型和历史回放。团队成员可以在解压或克隆后启动本机服务。

```sh
python3 -m http.server 8080 --directory web --bind 127.0.0.1
```

在浏览器访问 http://127.0.0.1:8080/ 。请通过 HTTP 加载模块。实时行情由浏览器直接访问交易所，取决于当地服务可用性。请遵守交易所条款和当地规定。

- 默认币安量价版，OKX 需手动切换。行情缺失、报价过期或时钟不符时会暂停，实时区不展示存档信号。
- 量价版（Price）使用本所量价、指数价、标记价及已完成的 1 小时和 4 小时走势。两所单独训练。
- OKX 完整模型（R15）还要求连续 12 根 5 分钟线对应的逐笔成交。使用公开 trades-all，按 0.01 BTC 每张换算，校验 ID、OHLC 及总量。请保持前台超过一小时，失焦、断流或丢包后重新积累。币安完整模型需要历史可见深度分档，页面只提供该模型的历史检验。
- 每根 5 分钟收盘后重算，触发后本浏览器按市场与模型跳过 6 根。未打开期间不计算、不补发。设备本地记录无法跨端去重。
- 内置参数的适用期为 2026-12-16 至 2027-01-14 的 UTC 开盘日。到期暂停，更新需要新近已核验数据和重训。单独重跑仓库内的固定数据不会延长有效期。

## 在面板核对提醒和漏报

实时区和历史区共用交易所，模型分别选择。实时走势展示已收盘的五分钟价格和成交量，鼠标移动、触摸拖动或键盘左右键可查看单根数据。区间涨跌用第一根开盘价和最后一根收盘价计算。收到 OKX 逐笔成交编号缺口时立即清空旧分数，等待连续核验。

- 在**历史复盘**选择量价版或完整模型。币安完整版可独立查看历史。按多空筛选后，方向正确率按提醒收盘到 60 分钟后核对。异动捕捉率和漏报率按所选方向的事件计，误报率按未匹配提醒占比计。
- 在**提醒明细**筛选方向错误、异动误报或提前命中。展开查看延迟入场价、到期价和五分钟收盘路径。在**漏报分析**按原因筛选未配对事件，完整版还提供全部可行提醒时点的门槛、冷却和数据缺口诊断。
- 默认使用 [四版本研究](research/codex-b/versions/report.md) 的 5 分钟延迟、单边 5 bp 手续费和 2 bp 滑点。选择 5 分钟、10 + 0 bp 可还原下方原版口径。改变延迟与成本仅重算净变化，终点保持 60 分钟，提前事件匹配仍使用固定的 5 分钟条件。面板均不计资金费。
- **模型对比**按同一交易所、方向、延迟和费用比较历史方案。V16 完整模型仅有币安结果，趋势周期另见研究报告。未通过验证的组合不用于实时信号。面板不发通知、不下单。

## 从哪里开始读代码

| 目录 | 内容 |
| --- | --- |
| [web/engine.mjs](web/engine.mjs) | 实时特征、2,048 条对称路径的方向加权、双向门槛及冷却 |
| [web/market.mjs](web/market.mjs) | 两所公开行情、跨周期校验和逐笔成交汇总 |
| [web/app.mjs](web/app.mjs) · [chart.mjs](web/chart.mjs) | 手机看板、行情与成交量图、交易所切换及断流暂停 |
| [web/history.mjs](web/history.mjs) · [review.mjs](web/review.mjs) | 历史复盘、配对核对与费用情景重算 |
| [tools/panel.py](tools/panel.py) | 用原始行情、事件归档和四版研究表生成历史复盘补充数据 |
| [research](research/README.md) | Python 训练、C++ 路径计算、原始研究输入、冻结对照、滚动检验和结果 |
| [tools/export.py](tools/export.py) | 从相同研究输入导出当前部署参数、历史提醒与跨语言测试样本 |
| [tests](tests/) | 行情异常检查、Python 与 JavaScript 对照和 OKX 成交回放 |

## 复现实验

仅运行浏览器端离线校验需 Node.js 22 或更高版本，无 npm 依赖。

```sh
node tests/guards.mjs
node tests/test.mjs
node tests/tape.mjs
node tests/review.mjs
```

运行 `python tools/panel.py --check` 可核对 `web/review.json`。使用 Python 标准库，读取两所原始行情和固定研究结果。若重新导出 `archive.json`，请同时执行 `python tools/panel.py` 并一起发布整个 `web/` 目录。复盘数据缺失或核验失败时不显示统计，刷新按钮可以重试。

选用 Playwright 和 Chromium 的环境还可运行 `python tests/panel.py`。此测试在本机拦截所有请求，使用时间平移后的归档行情测试交互、断流和多种屏宽，仅用于界面校验。安装了系统 Chromium 时自动使用它。

完整研究包按 Linux、Python 3.12 和 g++（C++17）验证。安装依赖后可离线复算。为保持数据散列一致，仓库保留原始文件字节。用独立工作副本复算，生成的 CSV 写入 research 根目录，参考输出保存在 research/ref。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r research/requirements.txt
(cd research && python repeat.py)
python tools/export.py
node tests/test.mjs
```

附加的连通性检查会访问公开行情接口。可选 `--curl` 使用本机 curl，`--bn` 选择币安，默认 OKX。测试只打印连通性和核验状态。

```sh
node tests/check-live.mjs
```

## 末段 90 天的主模型结果

| 交易所 | 模拟提醒 | 严格提前命中 / 全部异动 | 一小时方向正确率 | 每条净变化 |
| --- | ---: | ---: | ---: | ---: |
| 币安 | 553 | 54 / 256 | 49.91% | −19.39 基点 |
| OKX | 571 | 55 / 259 | 51.31% | −17.23 基点 |

一小时方向从提醒收盘价算起。模拟净变化从等待 5 分钟后的开盘价算至原第 60 分钟，进出各扣 10 基点，不含额外滑点、资金费或杠杆。窗口可能重叠，不能加总为账户收益。结果不能用作单次信号概率。行情归档的时间范围为 2025-12-16 至 2026-12-15，共 365 个 UTC 日。主研究使用末 180 天，末段历史经过重复分析，两所高度相关。仓库内包含聚合市场数据与用于离线测试的历史逐笔片段，来源与质量检查见研究目录。

## 协作约定

在 `research/shared` 使用独立的课题目录，遵循[同步与冲突处理说明](research/codex-a/parallel.md)。先写明假设、口径、时间段和费用，再记录表现及未通过的检查。保留原始基准，新增结果另存。提交时请附复现命令、上行与下行各自的变化，以及没有改善的地方。请勿提交个人凭据、账户截图、运行日志或任何交易权限。

## 可选的 Muse 模拟端

[tools/muse.mjs](tools/muse.mjs) 复用网页的 OKX 量价模型，使用 Node.js 22+ 和 curl。生成的单文件可在单独目录运行，无需安装依赖。每个动作仅执行一次，程序本身不发送通知、不创建或改动定时任务。

```sh
node tools/make-muse.mjs v18.mjs
node v18.mjs --test
node v18.mjs --check
```

自检和公开行情核验均成功后，外部调度器可在 5 分钟收盘后约 20 秒调用 `node v18.mjs --run`。只在 notify 为 true 且收到时尚未到 deliverBeforeMs 的情况下转发 message。其他情况静默，超过本根收盘后 90 秒不再发。调用 `node v18.mjs --status` 获取已记录提醒的一小时方向计数。只有本地计划的模拟提醒计入统计，不能证明通知实际送达。状态仅保存在脚本同目录的 .btc-v18/，请勿提交到 Git。行情不完整、接入失败或参数到期时暂停。OKX 逐笔完整版仅用于网页前台和研究回放。
