# BTCUSDT 永续 · 少发提醒能否提高开仓方向准确率

**月均 20.47 条，模拟收到后 30 分钟判对 425/737，准确率 57.67%。** 看多 213/375（56.80%），看空 212/362（58.56%）。按当前条数要达到 70% 需判对 516 条，还差 91 条。没有证据支持将本轮模型或筛选条件升级到现有系统。

[手机图](review/summary.png) · [下载中文复盘表，含全部 980 条](review/RG03.xlsx?raw=true) · [筛选与上限](delivery/README.md) · [盘口与数据质量](depth/README.md) · [复算命令](REPRODUCE.md)

![分侧准确率与逐月数量散点图](review/summary.png)

## 最有用的三个发现

1. **筛选丢掉了许多本来正确的方向。** 原 G 选出 980 条，其中 927 条满足当天及前一天盘口条件。按当时已知的四套模型历史排名，用 D 的方向，保留 737 条。剔除的 190 条里有 106 条原本判对、84 条判错。准确率只提高 0.38 个百分点，按月重抽的 97.5% 描述区间为 −1.51 至 +2.30 个百分点。保留下来的时点四套模型全部同向，按原 G 判向结果相同。[筛选明细](delivery/screen_results/individual.csv)
2. **相近的总体准确率掩盖了逐条变化。** 延迟 1、2、5 分钟分别判对 436、425、427 条。2 分钟与 5 分钟都对的只有 364/737（49.39%）。这项压力指标比单看 2 分钟严格。若同时要求行情还未启动、收到后留出至少 5 分钟、先向预警方向走出 0.20% 且终点仍同向，2 分钟为 158 条，两个延迟都满足的为 92 条。[分侧与延迟](delivery/screen_results/summary.csv)
3. **月均足够，逐月不稳。** 主段 36 个月各有 6 至 43 条，19 个月达到 20 条。若另外要求当月方向正确率也至少 70%，只有 2024 年 6 月达标（21/30）。按独立行情规则识别的 15,897 段中，2 分钟延迟下提前同向 93 段、反向 89 段，15,715 段无提醒。月度频率、每条判向和全市场漏报分别核算。[逐月表](delivery/screen_results/monthly.csv) · [波段表](delivery/screen_results/recall.csv)

## 判定方法

- **时间隔离**　[币安公开归档](sources.csv)止于 2026 年 11 月 30 日。主段为 2023 年 12 月至 2026 年 11 月的 36 个 UTC 自然月。RG01 和 RG02 另列 2022 年 12 月至 2023 年 11 月。以季度起点 B 向前取训练数据，原模型用 [B−661 天,B−121 天)，盘口配对模型用 [B−301 天,B−121 天)。最后一个训练标签对应的 T+35 分钟须早于训练截止。此后隔离 1 天，再留过去 120 天提供排名参照。季度内不重训。历史已多次研究，时间隔离和复算均不能替代新的前瞻验证。
- **方向**　整点或半点 T，近 10 分钟波幅不超过 0.20% 才考虑。最近一小时波幅在此前 28 天同长度窗口下四分位内归压缩，否则按 4 小时路径效率是否至少 0.40 区分趋势和震荡。原始输入含永续价格与主动成交量，现货、币本位输入另滞后 2 分钟。两个逻辑回归分别学习多、空。在延迟 2 和 5 分钟下，随后 30 分钟都严格同向才是该侧正例。分数之差确定方向，绝对差用于同状态同预测侧的历史排名，跨侧共用 60 分钟冷却。得分仅用于排序。[设计](DESIGN.md) · [锁定格式](LOCK.md)
- **收到后核对**　主判定以 T+2 分钟的分钟开盘价为起点，比 T+32 分钟开盘价。涨则多对、跌则空对，持平或无价不计对。改变延迟时结束时点也平移。独立波段由 5 分钟网格识别，按首次触及去重 60 分钟，有效覆盖要求提前 5 至 30 分钟收到。独立波段终点仍需至少走出 20 基点，分母与单条是否提前不同。[计分](score.py) · [波段定义](observe.py)
- **费用单列**　737 条按方向的平均 30 分钟毛变动为 +1.34 基点。按两端各 7 基点及资金费，平均净变动 −12.67 基点。每端 15 基点时为 −28.67 基点。按实际两端名义金额、期间左开右闭结算的费率和标记价计算。1 基点为 0.01%。30 分钟终点只用于统一比较，无法推断实际接收、成交价或个人平仓结果。

## 哪些方法没有通过检验

| 问题 | 主段结果 | 应如何使用 |
| --- | --- | --- |
| [RG01 按行情分模型](PLAN.md) | 分开拟合 R 为 525/967（54.29%），共用斜率 G 为 560/980（57.14%） | 互换时点后，R 相对 G 的判向差为 −0.52 个百分点，区间 −1.73 至 +0.53。R 在自己时点落后最佳对照 U 0.83 个百分点。[同刻](tables/same_clock.csv) · [区间](tables/intervals.csv) |
| [RG01 进一步减少提醒](tables/summary.csv) | R 的高排名组为 139/251（55.38%），月均 6.97 条 | 单靠更少的提醒未达到目标。 |
| [可用性诊断](AVAILABILITY.md) | 固定 A 的权重，仅允许币本位缺口时继续判断，新增 160 条缺口提醒，却使原 179 条不再入选 | 排名和冷却随可用性变化，独立波段同向覆盖由 107 降至 92。[替换](tables/replacements.csv) · [覆盖](tables/wave_transitions.csv) |
| [RG02 改到每小时第 15、45 分钟](phase/PLAN.md) | G 为 507/933（54.34%），直接训练提前目标 H 为 493/963（51.19%） | H 方向差 −3.15 个百分点，双延迟均提前的比例由 14.04% 升至 16.72%，两项区间均跨零。[结果](phase/results/summary.csv) · [区间](phase/results/intervals.csv) |
| [RG03 添加当天盘口](depth/README.md) | 927 条共同提醒里，无盘口 B0 对 529 条，当天 D 对 531 条，昨天 Y 对 530 条，原 G 对 534 条 | D 对比 B0 在 2 分钟多对 2 条，5 分钟少对 2 条。让 D 自行选时仅 511/996（51.31%）。 |
| [RG03 筛选与上限](delivery/README.md) | 从 D 原有 927 条删到 720 条，若要达到 70%，被删的 207 条中至少要有 180 条原本判错 | 只按四套模型的分歧和排名，实际筛去的提醒中仅 44.21% 为错误。上限分析不产出事后可交易名单。 |

## 交接与复核

以下是各阶段的 Git 提交。代码在独立研究分支 `research/direction-regimes-0c368e6`，起点为 [0c368e6a](https://github.com/sin199/btc-v18/commit/0c368e6a4450820d2c37bb4ffce2beb74eb760de)。旧实验、失败记录和未开放的前瞻窗口保持原状。全程仅本地历史模拟，无交易账户、下单、真实通知或线上改动。

| 项目 | 预案 | 实现或锁定 | 结果 | 复核 |
| --- | --- | --- | --- | --- |
| RG01 | [61f0c3db](https://github.com/sin199/btc-v18/commit/61f0c3dbb9399ab505ca71afa85a11a90d88c260) | [ce4e0750](https://github.com/sin199/btc-v18/commit/ce4e07506f98a22ab0e10a51c7c314a73dcc670d) | [11dbcd6a](https://github.com/sin199/btc-v18/commit/11dbcd6a87a936962adaa2d50c8070a7e815368d) | [f6012ea6](https://github.com/sin199/btc-v18/commit/f6012ea664b9b1763092a433d9a4a4d1e7f201fb) |
| RG02 | [d329004d](https://github.com/sin199/btc-v18/commit/d329004de600de35e3bdfbe64371085702c442ad) | [e633b808](https://github.com/sin199/btc-v18/commit/e633b8086b4b9fa32eb9e966cff40960542a69c7) | [949b38d8](https://github.com/sin199/btc-v18/commit/949b38d84e8e2a4130b57cee67dc7737275d7b09) | [6c46658e](https://github.com/sin199/btc-v18/commit/6c46658eb42a7a80ec6acea090c8859c2a00bd27) |
| RG03 | [0effc030](https://github.com/sin199/btc-v18/commit/0effc030ea5f70ab7b3a128161ecf6a74ee8c7e5) | [1c116b68](https://github.com/sin199/btc-v18/commit/1c116b68dd2628e5e67ad271a11f543742bce438) | [e5f51400](https://github.com/sin199/btc-v18/commit/e5f51400e5ae11f8c57098d230e7d8f899ca8b36) | [914443d3](https://github.com/sin199/btc-v18/commit/914443d39a50b483ae139c2a579a6c873ac206c7) |
| 盘口质量 | [04ae9d2d](https://github.com/sin199/btc-v18/commit/04ae9d2d0b733f36706d1dbdc83e0747cbcc6a22) | [ea9f0f39](https://github.com/sin199/btc-v18/commit/ea9f0f395404455739f163ee1ee761ff12510a4c) | [c2ff4043](https://github.com/sin199/btc-v18/commit/c2ff4043f324dd557cbc711b22849dade6b6660a) | [85f8746f](https://github.com/sin199/btc-v18/commit/85f8746f71ba68dc04fdff86449c408dfe06e8de) |
| 事后界限 | [4904c01a](https://github.com/sin199/btc-v18/commit/4904c01acbca0b1d2f8fc64b2005b13cbb407760) | [f6d09cec](https://github.com/sin199/btc-v18/commit/f6d09ceca8cc3abe5912bcd39909957984398e75) | [e534176a](https://github.com/sin199/btc-v18/commit/e534176a4821c22de297c3894ed67185f1adfc9c) | [bf60457b](https://github.com/sin199/btc-v18/commit/bf60457b340494e4e2c719477b11440e907fbe97) |
| 时序筛选 | [86744e4f](https://github.com/sin199/btc-v18/commit/86744e4ff4eac3a6df330405bbb20dcffd854ad5) | [adac7afb](https://github.com/sin199/btc-v18/commit/adac7afb4ef5fe039837b9774dc9cd6882050292) | [03d66bd9](https://github.com/sin199/btc-v18/commit/03d66bd965480dff157b6d95d373204eecef3f51) | [8cc2dcfc](https://github.com/sin199/btc-v18/commit/8cc2dcfc4e7bd2656ca80782f95137e685a15a42) |

复核用另一套代码重建输入、标签、拟合或计分，另在重新检出的代码上跑全套比较。见 [RG01 审计](AUDIT.md)、[RG02 复核](phase/check.json)、[RG03 模型复核](depth/check.json)、[盘口诊断](depth/health_check.json)和[筛选复核](delivery/filter_check.json)。相同市场历史不能累加为不同试验的独立样本。按整月重抽保留了月内相关性，不能消除跨月依赖和反复研究同段历史的偏差。

**给后续研究者**　复用原始时点与相同对照，优先验证价格已先动或观察到信号太晚时还有多少方向价值。现有四个分数在保留时点完全同向，再作表决无法纠正这批错误。若有新的独立输入，先记录能否提前观测、能纠正哪些错误以及会丢掉多少正确提醒，保留全体漏报和原预测。避免直接在这段历史上改排名分位追分。
