# LC08 离线复算

从 [research/shared 基点](https://github.com/sin199/btc-v18/commit/c1b6d184dd1ef28b3d81220008dcfb5e03c5307e) 建立独立分支 research/v23-silent-clock-c1b6d18，文件仅新增在 research/shared/v23/silent-clock。保留共享线上的首显逻辑和其他研究者的后续更新，未更改既有实验、前瞻封存或发布环境。

[主预案](https://github.com/sin199/btc-v18/commit/af7def4cba7ac465c8464e7aecd5462eba0f9cb2) · [预测实现](https://github.com/sin199/btc-v18/commit/c802851bfcb038f9508282fe8ef12ecd0dd85858) · [预测锁](https://github.com/sin199/btc-v18/commit/886b2637135592c5bd542b9ab4bd01b547fdd555) · [计分实现](https://github.com/sin199/btc-v18/commit/74f58103ef0de2a72a20d70a10e6338b07d9390c) · [主结果](https://github.com/sin199/btc-v18/commit/fd08589281c63a27e6dadafa028068aa74d301f2) · [独立复核](https://github.com/sin199/btc-v18/commit/373544e9194c6e7c682d7f917b86adc6d06a3af6) · [补充预案](https://github.com/sin199/btc-v18/commit/d808b0aa378f095ea83925fc271d5d8585e88ee8) · [计时实现](https://github.com/sin199/btc-v18/commit/dc2d7e8b1dc18ed7f9ff059be0913b5d2fc70d34) · [重复索引修复](https://github.com/sin199/btc-v18/commit/abe01d4d57a8a5e0a330dd8aa10973df8aea1dc0) · [计时结果](https://github.com/sin199/btc-v18/commit/105086607c340bc01ef720655d04c1b49d34cf98) · [动态规划复核](https://github.com/sin199/btc-v18/commit/12c0821417581efdc10bc85f651c2c7bf751df20) · [原始核对与草稿检查](https://github.com/sin199/btc-v18/commit/74cc6a1a11b221308eb270f334ab40920326c342)

## 输入与边界

1. [输入清单](INPUT.sha256) 包含 [LC05](https://github.com/sin199/btc-v18/tree/ba231069403a91486c62e10b09d5a650918780f5/research/shared/v23/before-touch) 的 data.py、events.py 和 out/calls.csv，后者保存在 source/lc05_calls.csv。原始预测只用于核对。未读未开放的前瞻封存。
2. BARS 放按 [RF01 数据说明](https://github.com/sin199/btc-v18/blob/a232a4d9a2e0117a5302c4a92922b488d669e859/research/shared/v23/receipt-flow/REPRODUCE.md) 制备的 perp.npy 和 spot.npy。ARC 是 [历史数据目录](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes)，只用 index_gap/rank-market/first.npz、onset_clock/settlements.csv 和 premium/market/waves.csv.gz。检查五份文件的 [SHA-256](data.py)。
3. ZIPROOT 放 [74 份 Binance 月包](archive.csv) 和各自网址后加 .CHECKSUM 的校验文件。本地文件名形如 perp-2023-11.zip、spot-2023-11.zip，各自追加 .CHECKSUM 为配套文件名，保留内部交易所原名。这里使用已有公开数据缓存。核对每包摘要、成员名、时间戳与顺序。2025 年起现货时间换算为毫秒。价格乘 100，永续与现货数量分别乘 10³、10⁸。2023 年 11 月至 2026 年 11 月合计 3,242,880 行，覆盖首段特征前的预热期。开高低收、量、主动买量和笔数与分钟数组一致。无缺分钟，225 行零量，不用零量补成有效成交。
4. 首笔归档的笔数与永续 K 线笔数另有分歧，完整 1,578,240 分钟中 239 个，测试期 144 个。保留原有效性口径，首笔需无疑点、价格等于分钟开盘、有成交且延迟在 [0,10) 秒。首笔只作取价代理，未计真实下单、网络或成交冲击。资金费按入场后到出场含当刻计，成本为双边情景值。

## 复核范围

- [预测](predict.py) 按每五分钟的 T 只读 [T−65 分钟,T) 的完整行情。2023 年 12 月起共 315,641 个网格，63,542 个原始候选，原冷却保留 18,334 个。按接近上沿和下沿分开，分别拟合多、空目标。每个测试块先取之前九个月减末七天拟合，再取最近三个月减末七天校准，训练标签最迟 T+36 分钟成熟。滚动训练中缺价排除 9 行次。校准不用收益标签，A、C 各块校准期均发 72 条。测试时跨块连续冷却，未按测试量补报。
- [独立预测复算](check_fit.py) 复原原始候选、训练、门槛与时点，测试期 42,390 个候选逐字段一致，旧冷却下 12,135 个与旧版一致。[报告](fit-check.json)。另将 A 的 1,340 行与 LC05 原版 out/paths.csv 中 A 的相同排序记录逐列比对，一致。
- [价格与波段复算](check_paths.py) 从锁定预测和市场资料重做 10,674 行收报路径、123,768 行波段标记及其归因。[报告](price-check.json) 中净值误差小于 6×10⁻¹⁴ bp。[汇总复核](check_stats.py) 另从逐条记录重算分组、漏报变动和区间，[各表通过](stats-check.json)。同一行情反复研究，区间未作多重比较校正。
- [补充计算](lead.py) 由永续分钟重建波段并与参考表逐个核对。第一次运行在同波段重复行的 Pandas 索引比较处中断，修复为按位置比较并加入回归测试，未改动主结果或计时定义。[补充复算](check_lead.py) 复用独立定价模块，遍历 84,780 个候选与延迟组合（含 2 个无效入价），用前缀动态规划核对最早可行时点贪心算法的 12 项上限。[报告](lead-check.json)。这些复算验证计算一致性，不提供一份独立市场样本。
- 主比较 C 和 A 时点不同。仅把同一 639 个时点的 C 和 D 映射为 [V23 草稿检查](../workflow/README.md) 中 A 和 B，核对 2,556 行。[检查结果](gate-check.json) 与[六类故障注入](challenge-check.json) 均可复算。故障仅写到临时副本。不注册永久案例，不将草稿检查视为方向达标。

## 从仓库根目录复跑

Linux，Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、Node 24.22.3 和 GNU 工具。BARS、ARC、ZIPROOT 为上列输入目录，NEW_DIR 必须是仓库外尚不存在的路径。SHA-256 和逐字节比较需要一致的数值和序列化环境。

```bash
V=research/shared/v23
bash "$V/silent-clock/replay.sh" "$BARS" "$ARC" "$ZIPROOT" "$NEW_DIR"
python -B "$V/workflow/run.py" --base c1b6d184dd1ef28b3d81220008dcfb5e03c5307e --expect-head "$(git rev-parse HEAD)"
```

第一条校验分阶段清单和 14 个单测，从原始输入重建预测后先核锁，再重建主结果、补充表、四份复核报告和草稿检查。第二条要求干净检出及完整历史。精简检出还应包含 workflow、supervised 的测试及 live 目录、t9/trend.mjs 和 d8/flow/inputs 的测试行情文件。此处执行的是离线测试。
