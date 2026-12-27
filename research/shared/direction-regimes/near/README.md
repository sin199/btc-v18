# BTC 永续盘中预警研究 · 方向与送达

在 2023 年 12 月至 2026 年 5 月的 30 个月里，量价方法月均 26.2 条，模拟 3 分钟收到后判对 **410/787（52.10%）**，同一时点固定看多对 404 条。多看一分钟或增加筛选均未提高准确率。2026 年 6 至 11 月单独测试的近档盘口也没有可靠改善。保留模拟研究，不升级任何正式提醒。

[下载中文逐条 Excel](https://raw.githubusercontent.com/sin199/btc-v18/361bf8d45f2f081840784567365ebf5008798287/research/shared/direction-regimes/near/review/BTC-research.xlsx) · [查看月度图](review/monthly.png) · [30 个月全文](price/README.md) · [半年盘口实验](BOOK.md) · [送达时效](arrival/README.md) · [复算方法](REPLAY.md)

## 为什么只缩量行不通

- 月均 20 条在 30 个月中至少要 600 条，70% 至少对 420 条。合并三张清单、允许事后知晓结果、每个时点任选一种已发出的方向，3 分钟收到最多也只有 414 个时点存在正确方向。
- 两档共用同一清单，并遵守每次间隔至少一小时，留 600 条时较低一档最多对 411 条。要求两档多空分别都达到 70%，每侧至少 100 条，即使事后任选也最多只留 585 条，月均 19.5 条。整数规划与独立枚举 294,912 组可用方向组合结果相同。
- **68.50% 是这批已发出方向的事后上限，无法用作预测准确率。** 未发出的候选、新的方向证据和不同模型不受此限。[计算假设、独立复核和适用边界](price/ceiling/README.md)

## 收到后还能否使用

| 30 个月的模拟方案 | 月均 | 3 分钟收到 | 6 分钟收到 | 3 分钟严格提前对 |
|---|---:|---:|---:|---:|
| 量价 P | 26.23 | 410/787 | 408/787 | 126 |
| 再等一分钟重判 J | 26.23 | 404/787 | 400/787 | 125 |
| 方向一致且未碰线 Q | 22.13 | 337/664 | 342/664 | 124 |
| 同一 P 时点固定多 | 26.23 | 404/787 | 408/787 | 141 |

P 主档看多对 210/393（53.44%），看空对 200/394（50.76%）。比同刻最强简单对照多对 6 条，按月共同重抽的差值区间跨零。J 改判 14 次，改对 4、改错 10。Q 的独立冷却让 5 条此前没有的提醒进入清单，主档均未判对。P 主档 30 分钟毛均值 +0.43 基点，扣每端 7 基点和资金费后 −13.57 基点。此处观察终点只为比较，不模拟个人的退出方式。

**能保留的是一项时效标注。** 预留 60 秒，最晚在 T+120 秒检查一次已经结束的分钟。在 T+180 秒收到前曾触及上下 20 基点的 153 条里，有 119 条当时已经可以识别，另有 34 条在余下时间触线。如果直接删去已识别的 119 条，剩下的方向正确率只有 51.50%，且会少覆盖 14 段独立的同向波动。保留[离线标注函数](arrival/state.py)，不自动反转或删除原研究判断。

## 证据索引

| 阶段 | 设计及输入 | 结果及复核 |
|---|---|---|
| RG10 固定时刻、RG11 自选时机、RG12 数据异常 | [预案](https://github.com/sin199/btc-v18/commit/c962de24c756c1bc47588a4b56e0cdfad72b0aed) · [异常定义](CONTINUITY.md) · [名单](https://github.com/sin199/btc-v18/commit/0718ecb061985fbd080a90df2d3dd7efdf9a6ca5) | [半年结果](https://github.com/sin199/btc-v18/commit/d7b67b3b3cd320332cfd91cbcd40b7998f9f911b) · [独立解码](https://github.com/sin199/btc-v18/commit/f016f0180444e63441bc71c01ead851805bab5cb) · [复算](https://github.com/sin199/btc-v18/commit/ad675ae3049d0f56a5eb4cca012aaa889b87020d) |
| RG13 较早的五个半年块 | [预案](https://github.com/sin199/btc-v18/commit/3976c4a1b0ffdbed6647700da89f28c52a69deeb) · [模型](https://github.com/sin199/btc-v18/commit/fef1ca748ae9db9a90eec23d08b73d31e91b3dfd) · [名单](https://github.com/sin199/btc-v18/commit/9cc6376a9c63701a469c4136b80db692bebea14a) | [计分](https://github.com/sin199/btc-v18/commit/76af715fc1be82061288a79c784c56f8dbba4dbb) · [第二套拟合](https://github.com/sin199/btc-v18/commit/f4c2f328c867de5d838c9baf49830ac4bec99b77) · [独立核对](https://github.com/sin199/btc-v18/commit/79b960dc345b281f117883e9e4cf8a8a6098f949) · [逐笔重读](https://github.com/sin199/btc-v18/commit/32bb75a8b38b0750855c4e66f98558ce6fe0494d) |
| 状态标注和数量边界 | [时效定义](https://github.com/sin199/btc-v18/commit/0a08df4ddca88e45c0cf7bc99ca3227d02bbd37c) · [状态](https://github.com/sin199/btc-v18/commit/b8d456d4a50ffddb48e4565c35e886383373bb3f) · [事后分析范围](https://github.com/sin199/btc-v18/commit/5ec4542583e2b8bc0fa91812ed68f90dee33ffb8) | [时效](https://github.com/sin199/btc-v18/commit/102eca09d9c08dc15be49953b31c54708e349782) · [核验](https://github.com/sin199/btc-v18/commit/476c51bc5ef219e189f4f788769cb2c3a2b8bf10) · [界限](https://github.com/sin199/btc-v18/commit/cc13a555b38034f959f9ab1e7a6a8043a0eede90) |

历史数据均来自 Binance Vision 的 BTCUSDT U 本位永续。时间为 UTC，两个时段使用不同训练集，不合并估值。两次独立解码覆盖 679 个交易日。原始成交存在编号跳号。保留[2024 年 7 月的一分钟差异](price/discrepancy/README.md)、[2026 年 6 月标记价月包缺日](MARK_GAP.md)、[缺档和逐秒缺价](BOOK.md)。实际传输延迟与成交质量未知。研究在查看过其他历史结果后设计，不能代替未来检验。

## 给下一位研究者

基于[上轮现货与永续交接](../spot/README.md)的独立分支 `research/near-book-51e5798`，本轮只新增 near 目录。[共享进度](https://github.com/sin199/btc-v18/tree/research/shared)和[研发说明](https://github.com/sin199/btc-v18/blob/research/btc-lab/AGENTS.md)另行维护。与其他窗口的 V23 观察分开，不访问未开放的前瞻结果。

优先检验能带来新增正确时点的数据。一个可以直接开始的对照是从[完整候选时钟](price/locked/actions.csv.gz)识别因原冷却而未发出的机会，**预先确定**所需独立证据和重启规则，整段重放并逐项列出新补入、被挤出及改向的净贡献。不能在结果表里只加新机会而不删除新冷却挡掉的旧提醒。历史反复使用只支持提出假设。
