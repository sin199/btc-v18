# 证据、复核与解释边界

[主结论](README.md) · [复算指引](REPLAY.md) · [文件摘要](REVIEW.sha256)

本轮以[上轮 RG22](https://github.com/sin199/btc-v18/commit/bafcc5cb9966e93cd2f92361babacdbf28501a40) 为父版本。[研发授权](https://github.com/sin199/btc-v18/blob/b7764ffa2227a7f0be036d6259b8e1a459a870f4/AGENTS.md)、[共享说明](https://github.com/sin199/btc-v18/blob/3f8bebc80443204fe39497902ce2cbfe6ff16bf0/research/codex-a/parallel.md)及[共享分支的 V23 研究](https://github.com/sin199/btc-v18/blob/3f8bebc80443204fe39497902ce2cbfe6ff16bf0/research/shared/v23/event-rank/README.md)均已检查。V23 与其他窗口的观察时钟不同，不合并，未读取前瞻封存。这里在同一套公开历史上探索独立数据源，分块不代表此前无人看过这些日期。

## 证据顺序

1. 事先发布[主规则](https://github.com/sin199/btc-v18/commit/edc618577d02a7867928dc72abc3553413000f42)、[刷新拆分](ARRIVAL.md)、[时机解释](LEAD.md)、[切换上界](LIMIT.md)、[减半规则](https://github.com/sin199/btc-v18/commit/159a785ae8835343d68a31fad6c5732c33b0c301)和[恒定门槛边界](https://github.com/sin199/btc-v18/commit/d7293318f8618e0943cb7061ccbec512c6544d6d)。已知先前研究结果，规则写在本轮统计页取齐和生成新时点之前。各项单独分析，不挑最高的一项作主检验。
2. [输入](https://github.com/sin199/btc-v18/commit/8045b21d369f5f48f43b936b91e1dbf937428b2a)、[时点](https://github.com/sin199/btc-v18/commit/5102ff1fabd8443888849f48a8391e4b860c04bb)、[方向](https://github.com/sin199/btc-v18/commit/a0f7f435626b28a7bfedafa4ca25c3455fbbc7ac)、[送达前更新](https://github.com/sin199/btc-v18/commit/289f66a8105bcb1cb5f92fb076cbf7cce640641b)、[每一对候选的发或不发](https://github.com/sin199/btc-v18/commit/6202d951f56635c95fb4f330fafd2b2d4cdb9868)均先提交。原始历史行情曾用于早期研究及归档校验，流程隔离的是这轮的选时、建模和计分。
3. [预测复核](https://github.com/sin199/btc-v18/commit/0364eed613defd937fadf2ad4e80ac837ca5eb00)和[减半复核](https://github.com/sin199/btc-v18/commit/35cce01d15a67f74c224873f5d5f9f60e6e94a9b)完成后才生成[本轮首尾计价](https://github.com/sin199/btc-v18/commit/8ab40cb6e127980c70b1e5ccc1beb690963e4fa4)。随后发布[方向与漏报](https://github.com/sin199/btc-v18/commit/7e7614070a9fb0f6ae1a6a0c0ba0a16d1768688d)、[减半](https://github.com/sin199/btc-v18/commit/acf2d9298dfdc4a3976619073aa9e29547e25092)、[门槛边界](https://github.com/sin199/btc-v18/commit/f955ccd621cc5a9702e9331b7b95356c0ad000ef)及[独立复算](https://github.com/sin199/btc-v18/commit/b5ce7c8bb89d7490557ba5f296a5ebd027da08b4)。只有数值异常追查是在结果已知后追加，使用原结果不变。

## 两家交易所的记录分别证明什么

- [Bitfinex 548 页请求与摘要](sources/pages.csv)覆盖 2021-12-01 至 2026-12-01 左闭右开。实际 5,257,451 个多空观测，未填补。两个方向分别缺 715、714 分钟，合并有 715 分钟缺一侧或两侧。独立程序逐行用十进制重算并核验 3,652 个日摘要。[原始统计](sources/summary.json) · [独立核对](position-check/check.json) · [断档](position-check/gaps.csv)
- 下载早期遇到 HTTP 429，遵守冷却后用间隔至少 4.25 秒的公开请求继续。按[取数检查规则](INPUT_AUDIT.md)在 12 段合并断档中换边界复查 10 段。20 次请求中 1,201 个重合值一致，1,425 个按侧计的缺值仍缺，没有恢复或修订。只说明换这些边界未得到更多记录。最长连续不变达 1,416 个相邻分钟间隔。主窗 115,706 个满足窄幅及量价条件且有完整时间长度的五分钟点中，68 个因仓位不足无法使用。两个时间表主版最终选中的所有时点都具备完整输入。[补查](gap-probe/check.json) · [窗口损失](availability/counts.csv) · [入选时点](availability/selected.csv)
- 这些统计只反映单一场所的已报告 BTC/USD 融资仓位存量。档案没有当时的发布时间或实时版本，不能推断资金动机、强平或当时真实可见性。以 5 分钟为主假设，15 分钟重做后，J 主窗为 324/631、332/631。一周加 5 分钟的旧值对照为 301/583、305/583。时点都可能变化，不能把差值解释成纯发布延迟效应。
- [币安公开数据](https://data.binance.vision/)按[上游归档](../onset_clock/months.json)重建。另读 181 个相关压缩包，核对 2,629,440 根永续分钟线、3,288 次测试期结算。1,177 次结算偏离名义边界，成本按实际毫秒左开右闭，基准是上一分钟标记价收盘。首尾分别以各自名义的 7、15 基点计成本，固定时间不等于个人退出。J 主窗两档各有 37、33 行跨结算时刻，扣费前方向平均变动 +1.18、+1.08 基点。高成本下净 −28.85、−28.94 基点。[币安独立核对](sources/binance.json) · [分组净值](results/summary.csv)

## 逐笔与计价

使用[上轮 1,096 份日摘要](../index_gap/rank-days.csv)复核已有首笔表的全部 1,578,240 个分钟。空分钟 33 个，另有 3 个首笔等待达到或超过 10 秒。与月线有差异的分钟 239 个，其中 149 个首价有异。只对 2023-12 至 2026-11 的计价使用该表。

- [本轮账本](observations/facts.json)含三种仓位滞后假设共 7,312 个候选，仅 3,731 个不同决定时间，14,624 个到达情景全部有价。平价 9 个，关联的分钟曾被标记的情景 1 个。跨模型、到达时间及滞后假设的重复不能当成独立样本。
- 事先固定每月取各组第一条，36 个月共 72 条。复读 [54 个不同日包](raw/days.csv)的 187,649,285 笔，重建 77,760 分钟，[288 个端点](raw/prices.csv)的价格与首笔毫秒均一致。[核查结果](raw/check.json)
- 主版两档没有上述异常端点。唯一标记在 15 分钟假设下的 J，决定时间为 2024-10-21 08:20 UTC，等 2 分钟。后验复取[当日 3,394,848 笔和月包](exception.json)。08:52 对应逐笔 1,355 笔、分钟档 1,344 笔，最高、最低和开盘首价均一致。两条路径同为 68,553.00 到 68,438.50，方向均下。保留原标记，不归入事前抽查，也不能证明其他档案无误。
- 首条 J 的[主窗样例](examples/primary.json)和[近期样例](examples/recent.json)又通过公共接口单独回取并比对。2023-12-01 19:30 UTC 判断多，慢档 38,644.00 至 38,716.80，正确。2026-06-01 12:40 UTC 也判断多，慢档 72,248.20 至 71,820.90，错误。两条都由时间确定。样例展示复核过程，不推断胜率。

## 独立计算与漏报

- [第二套程序](audit_lock.py)使用独立的时间序列排名和 scikit-learn 重拟合 72 个多空模型。最短留空 1,444 分钟。核对 946,944 行筛选、36 次截断与 14,624 个带符号预测分数，方向差为零。另按单点计算检查 4,922 次更新与 24,610 个整数分数。两套算法使用相同市场样本，复算不构成新的市场验证。[模型复算](lock-check.json) · [刷新复算](update-check.json)
- [主结果复核](economic-check.json)从原价格重新扫描路径并以十进制核算 253,972 次有效成本，检查 12,474 行及 4 个主区间。[刷新复核](arrival-check.json)另查 48 组配对差异与 4 项区间。X11 相对 X10 在 P 两档净增 1、2 次，J 两档净减 2、7 次，四个区间均无严格正下界。
- [按行情反查提醒](waves-check.json)覆盖 15,897 段、1,224 行和 1,296 个交叉格。触线分钟改取最后一秒，J 主窗覆盖 92、96 段，近期 11、8 段。漏报含未送达与判断相反，不能简单用一减方向准确率得到。
- [半量检查](paired-check.json)逐个复核 2,461 个选择，包含 3 个没有搭档的末尾首位。核对 3,780 行、4 次区间与 360 组漏报。另有[时机](lead-check.json)、[固定门槛](cuts-check.json)及[任意切换](limits-check.json)的独立复核。所有分数门槛计算只报告上界，不输出事后名单。
- 仅在 J 中从 X 和 B 任选方向，若一条也不删，即使知道未来，两档最多分别对 423、431 次，仍低于所需的 453。允许事后任意删和两档独立切换时，理论最多能留 604 条达到七成。这不排除其他新方法，但远不是可实时复现的选择。若另要求严格提前且同一提醒只能给一个方向，每 600 条里两档较差的一档即使事后任选也最多对 248 次。这个更严口径不用于方向目标。[切换上限](limits.csv) · [严格提前上限](lead/timing.csv)
- [工作簿回读](report/check.json)核对 21 张表、231,554 个数据单元格。图和表均为本次研究的静态结果。
