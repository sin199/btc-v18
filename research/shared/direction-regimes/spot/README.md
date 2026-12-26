# BTC 永续方向研究 · 收到提醒后还有多少判断成立？

**月均达到 20 条，方向准确率未达到 70%。** 加入撮合笔数后筛出的 492 条，按 3 分钟模拟送达计，方向正确 280 条，比同一时点沿用原方向少 3 条。保留逐笔与分钟行情的核对方法，暂不采用本轮的方向修正或空向筛选。

[下载中文逐条工作簿](https://raw.githubusercontent.com/sin199/btc-v18/83aa3a7cacb7399acd416a0758eb4f1874faa357/research/shared/direction-regimes/spot/RG05-09.xlsx) · [查看对比图](summary.png) · [复算步骤](REPLAY.md) · [上一轮交接](../tape/README.md)

## 先看对用户有用的两项检验

**第一，数量够时，换方向能多对几条？** 币安 BTCUSDT U 本位永续，2024 年 12 月至 2026 年 11 月。以原来整点、半点的 665 个时点为起点，要求过去 120 天至少有 40 个非零 B 分数，且当前分数绝对值不低于其中至少四分之一。下表前三行使用完全相同的 492 个时点。3 分钟和 6 分钟指从原时点 T 到模拟送达的时间，均从送达起向后看 30 分钟。看多需涨、看空需跌，平价或缺价均不计正确。

| 同时点比较 | 3 分钟后起算 | 6 分钟后起算 | 两次均正确 |
| --- | ---: | ---: | ---: |
| G 原方向 | 283/492 · 57.52% | 279/492 · 56.71% | 235 |
| A 加永续价格与主动量 | 286/492 · 58.13% | 278/492 · 56.50% | 236 |
| B 在 A 上加撮合笔数差异 | 280/492 · 56.91% | 274/492 · 55.69% | 231 |
| 其中 B 看多 | 133/239 · 55.65% | 121/239 · 50.63% | 104 |
| 其中 B 看空 | 147/253 · 58.10% | 153/253 · 60.47% | 127 |

平均每月 20.5 条，范围 8 至 41 条，只有 12 个月达到 20 条。主档至少要对 345 条才到 70%，目前差 65 条。B 相对 A 的差值为 −1.22 个百分点，按月成对重抽的 95% 描述区间为 −3.15 至 +0.47 个百分点。[完整名单与基线](quality/README.md) · [逐月数据](quality/results/monthly.csv)

**第二，原先看起来很准的那组，换时点还能成立吗？** G 看空而 B 改多时，继续保留空向。原样本事后发现的 24 条中，两档分别对 19 条，同一条两档都对的有 17 条。为检验这一发现，预先写明条件，换到每小时第 15、45 分钟已有的 631 个时点，保持权重不变，在计分前锁定全部判断。

| 保留 G 空向 | 3 分钟后起算 | 6 分钟后起算 |
| --- | ---: | ---: |
| 原时点分歧组，事后发现 | 19/24 · 79.17% | 19/24 · 79.17% |
| 换时点分歧组，预先指定 | 10/29 · 34.48% | 15/29 · 51.72% |
| 换时点其余空向 | 157/286 · 54.90% | 156/286 · 54.55% |

新组只覆盖 13 个月，月均 1.21 条。若直接改判多向则为 19/29 和 14/29。两个方向都未达到目标。换时点仍处于同一段历史，不能当作新增 24 个月或前瞻验证。[换时点报告](transfer/README.md) · [检验前锁定名单](transfer/locked/decisions.csv) · [复核记录](transfer/check.json)

![原时点与换时点的方向判断及模拟延迟比较](summary.png)

## 提前性、延迟和成本

- **启动前提示**　3 分钟档的 B 名单中，101/492 条满足严格提前条件，送达前价格保持在 T 前收价上下 20 基点以内，送达后相对收到价首次单向触及 20 基点需在第 5 分钟至第 30 分钟之前，且首次触线与终点均须同向。另从市场独立扫描并去重的 10,314 次波段中，提前匹配同向 64 次、反向 64 次、漏报 10,186 次。两种计算使用不同锚点和分母。[漏报明细](quality/results/recall.csv)
- **延迟变化**　把 3 至 6 分钟的 181 种模拟延迟逐秒等权，B 的平均方向准确率为 54.97%。492 条中，200 条次次正确、132 条次次错误、160 条对错会变。单独固定判分终点，仅移动起价，仍有 117 条对错会变。未测真实通知时延，逐秒样本不能累加为独立信号。[逐秒比较与归因](delay/README.md)
- **费用压力**　仅用于比较的固定 30 分钟窗口，两端各扣 7 基点并计历史资金费，B 两档平均净变动为 −12.67、−13.24 基点。各扣 15 基点时为 −28.67、−29.24 基点。以计划时刻后 10 秒内首笔公开成交作参考。没有真实成交记录，也没有模拟个人平仓选择。
- **缺价边界**　换时点的 114,211 个逐秒情景中有 1 个在延迟 260 秒时找不到终点首笔，已查原日档。两档主结果及分歧组均不涉及该情景。保留[双时钟归因中止记录](delay/STOP.md)，不补价。起价与终点分别变化的补充检验限于原时钟全 665 条，另一套程序枚举了 [21,786,065 个价格对](delay/check_original.json)。

## 哪些东西值得保留

1. **用相同名单比较方向。** [现货试验](RG05.md)中，送达 150 秒的 X 判对 352/665，G 判对 368/665。98 次翻转中改对 41 次、改错 57 次。加入现货主动量的这套方法没有带来稳定改善。
2. **把编号跳号和已证实的行情缺失分开。** [严格编号条件](prints/QUALITY.md)仅保留 147/665。后续在两根已结束的分钟线核对开高低收、量、主动买量及笔数，1,960 根均吻合。多等 30 秒，恢复另外 518 条用于研究。另查出 7 日合计 144 个异常分钟，原时点覆盖的 35,280 个完整分钟均相符。替换异常日重建波段后，漏报统计不变。[异常日与复核范围](mismatch/README.md)
3. **保持时序隔离。** 新模型只用截至 2024-11-30 UTC 零时前标签已完成的历史，至少隔离一天。现货试验有 312 个训练时点，逐笔模型使用其中 278 个合格时点，多空分别拟合。新输入只到 T 后 90 秒，最后 30 秒用于核对分钟线，随后留 60 秒计算和送达。G 沿用父研究按此前资料季度更新的方向。历史已在之前研究中使用，不能消除反复试验的选择偏差。
4. **留给接手者。** 继续保留 G 与 A 作为同刻对照。后续若取得独立的历史盘口或实际送达时间记录，优先检验入场参考价变化能解释多少误判。先锁定方向和时点，再比较同一终点与固定时长两种判分。避免在上述 24 或 29 条分歧样本中继续挑秒数、阈值或改方向。

## 提交和复核

仅新增独立研究目录。所有报告及脚本均为离线历史模拟。没有接入账户、下单、改变线上服务或使用未开放的前瞻数据。复算时保留[跨月计分修复记录](prints/REPAIR.md)和[双时钟中止记录](delay/STOP.md)。工作簿涵盖 RG05 至 RG09 及逐秒敏感性，后续起价归因另见[补充表](delay/original_results/summary.csv)。

| 研究 | 预案 | 实现 | 判断或核验范围 | 结果 | 复核 |
| --- | --- | --- | --- | --- | --- |
| RG05 现货主动量 | [966baa2c](https://github.com/sin199/btc-v18/commit/966baa2c93ed2025c4d1ee6f51a4851485e2ba87) | [ddd9d208](https://github.com/sin199/btc-v18/commit/ddd9d20849fd22377e7cc53267cd536b276dd2cf) | [bd925c5a](https://github.com/sin199/btc-v18/commit/bd925c5a4f00c5115056565fcd1d050982f915f3) | [5643e051](https://github.com/sin199/btc-v18/commit/5643e051c3dee789297f1ca54ee31de711bbf212) | [623d49c6](https://github.com/sin199/btc-v18/commit/623d49c6af29a20dde3e6360a72bba1b2787ef80) |
| RG06 永续逐笔 | [a2c86a37](https://github.com/sin199/btc-v18/commit/a2c86a376574abf5f91591daf579b8e329bff8f2) | [0a3c75b9](https://github.com/sin199/btc-v18/commit/0a3c75b98bee1354e46daafae1421c1d9dd52a89) | [7d842d6b](https://github.com/sin199/btc-v18/commit/7d842d6bfc1c6dafe6c597fab1813ade75bf7202) | [06ea6cab](https://github.com/sin199/btc-v18/commit/06ea6cabd16076685baffa8d2cf893a0c1937ca9) | [09dbef64](https://github.com/sin199/btc-v18/commit/09dbef645fddbab78304f75dadbd2f250635dcf3) |
| RG07 分钟核对 | [e08d19f5](https://github.com/sin199/btc-v18/commit/e08d19f58ab1a2204f98107667309760c8ab5c50) | [e43a137d](https://github.com/sin199/btc-v18/commit/e43a137dc6520649fde4cd4d7a904d22cd6de8f0) | [92339e14](https://github.com/sin199/btc-v18/commit/92339e14131cf3732bbfb0bd2432f3fe7b293235) | [69a2eb2b](https://github.com/sin199/btc-v18/commit/69a2eb2b05210725cb70ed2a917818ba45a096bf) | [850c9441](https://github.com/sin199/btc-v18/commit/850c9441776688391ed6c93bb4c9f8d3e409acad) |
| RG08 异常日 | [81cc0dce](https://github.com/sin199/btc-v18/commit/81cc0dce4bc2c81905328cea4d5354ba93ebbe2b) | [ba4ce6b9](https://github.com/sin199/btc-v18/commit/ba4ce6b98e2c6116b5ef47cb6a0f40087445e02d) | [9171f2bd](https://github.com/sin199/btc-v18/commit/9171f2bd7681ef4197c4d99792b078f46f7da04a) | [2704dc70](https://github.com/sin199/btc-v18/commit/2704dc7055f20d08be148e8b7192a27f67499587) | [a217882c](https://github.com/sin199/btc-v18/commit/a217882c1667be222ede373cc3c4c3b0f6bcdc00) |
| RG09 更换时点 | [9737d899](https://github.com/sin199/btc-v18/commit/9737d899a0faeedd80c5777573aa317efef6c120) | [8bc241cf](https://github.com/sin199/btc-v18/commit/8bc241cf2791060d210c0e03e9411cffd9787011) | [39aa4b9e](https://github.com/sin199/btc-v18/commit/39aa4b9e8652a4586c42b91cf9ffa098d6566e38) | [8f74486a](https://github.com/sin199/btc-v18/commit/8f74486a02df1fbc105eea978ab2b99d3b22235c) | [706e0a14](https://github.com/sin199/btc-v18/commit/706e0a14be887a61a12b9070c80a615cd59d973e) |
| 逐秒延迟 | [f56084a8](https://github.com/sin199/btc-v18/commit/f56084a8049cc0be67e9d728eddd320fb915bfa2) | [40dccd8a](https://github.com/sin199/btc-v18/commit/40dccd8a0fc21a9874d5f8f141b45f83ab0aeb6c) | 沿用原判断 | [b06e7ab7](https://github.com/sin199/btc-v18/commit/b06e7ab769fd8e1b385d331a81cd59a663eb1c9b) | [df804b53](https://github.com/sin199/btc-v18/commit/df804b53a10261918d18d9008c40f5af56cd70c1) |
| 仅原时钟归因 | [55a90a04](https://github.com/sin199/btc-v18/commit/55a90a0446da90f444c0eab5d7fa5c84900e9a7a) | [00f450fb](https://github.com/sin199/btc-v18/commit/00f450fb874b233488c817841381af75eb6c01b1) | 沿用原判断 | [30eecbe7](https://github.com/sin199/btc-v18/commit/30eecbe75c0b8bec8a905d3333edcb78bdcf6dbc) | [f8dac59f](https://github.com/sin199/btc-v18/commit/f8dac59f78cd9a91939a183ecea2cde614c640ba) |
