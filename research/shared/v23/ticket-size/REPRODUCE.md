# LC07 复算说明

本轮从 research/shared@ac53ad846f7300a49804f6ac922b1230b519d9a5 建立独立研究分支 research/v23-ticket-size-ac53ad8，仅新增 ticket-size。主预案保留原件。复核者在实现前指出 L 同时表示区间下界和一个对照，后者更名 R。门槛上限属于主结果之后的追加诊断。未动既有失败记录、前瞻封存、账户、线上系统、看板或 Muse。

[主预案](https://github.com/sin199/btc-v18/commit/6c13196e409de3e9fa225b273ab3beaa7d034adc) · [列名消歧](https://github.com/sin199/btc-v18/commit/ab963f40019244b17b1115c8f7ece77624c71e3f) · [模型实现](https://github.com/sin199/btc-v18/commit/c1f8dc0aa9fde3e68e39ed5c5a6ef266a8fa7af7) · [锁定预测](https://github.com/sin199/btc-v18/commit/b06534c07fbff605128d966cf647f43d5dc57701) · [计数复核预案](https://github.com/sin199/btc-v18/commit/e1ea350f2242b39965b0c00c46e81aac7acbf97f) · [计分实现](https://github.com/sin199/btc-v18/commit/969f0cf27d18e47fbae69af31b5d604d85609e18) · [主结果](https://github.com/sin199/btc-v18/commit/1e0252380b40c51e07551e541285fcc8b655d91f) · [门槛检验预案](https://github.com/sin199/btc-v18/commit/959107813b731e195908168d29d0750ad21f5036) · [独立复核](https://github.com/sin199/btc-v18/commit/0469422200e954cebc79b6b5633df4f287f04b87) · [上界算法](https://github.com/sin199/btc-v18/commit/6fe05b7580ee0e286dbf2d93eb0a6f1c1cac5139) · [上界结果](https://github.com/sin199/btc-v18/commit/7f8e7cc3f4d6546f11c0e706caf4914eb16b912b) · [工作流和上界复算](https://github.com/sin199/btc-v18/commit/a67c10380a5268b394552119c8a9e85e69ba1021) · [原始资料检查范围](https://github.com/sin199/btc-v18/commit/d88a98695f0ec3380d7aa30c5f270d4b156abcf0) · [月包程序](https://github.com/sin199/btc-v18/commit/e8da19d19298faa7ee5ae9b39cd655c102bb9bc2) · [月包结果及复跑](https://github.com/sin199/btc-v18/commit/807feeade70925c64c14413b6ab5aec1f9dded5a)

## 输入与原始市场档案

- [INPUT.sha256](INPUT.sha256) 对应 [LC06 原件](https://github.com/sin199/btc-v18/tree/32e5a940efb3834332ef79980994d53dec2f5f9e/research/shared/v23/volume-location) 的 data.py、events.py、source/lc05_calls.csv、out/calls.csv。最后一个在此保存为 source/lc06_calls.csv。由 Git 对象读取并逐字节核对。仅将旧判向及其当时分数和时点作为输入，没有用旧测试结果拟合门槛。
- BARS 放已核验的 perp.npy 和 spot.npy，按 [RF01 数据说明](https://github.com/sin199/btc-v18/blob/a232a4d9a2e0117a5302c4a92922b488d669e859/research/shared/v23/receipt-flow/REPRODUCE.md) 生成。ARC 为 [历史归档](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes)。只用 index_gap/rank-market/first.npz、onset_clock/settlements.csv、premium/market/waves.csv.gz。输入的五个 SHA-256 在 [data.py](data.py) 中。
- ZIPROOT 放 [50 个压缩月包](archive.csv) 和每个网址末尾追加 .CHECKSUM 的原始校验文件。压缩包本地名按表中 market、month 拼成 perp-2024-11.zip 或 spot-2024-11.zip 等，校验文件在此名称后加 .CHECKSUM，保留内部原始文件名。使用已有缓存，未重新联网下载。[原始分钟核对](source_check.py) 读取交易时间、开高低收、总量、主动买量和笔数。2025 年起现货时间戳为微秒。价格以美分计，永续和现货数量分别乘 10³、10⁸。每市场检查 776,010 个唯一特征分钟，七个数值字段全部一致。此项验证覆盖 12,135 条候选所需窗口，不覆盖每个被冷却或未入选的网格，也不能证明历史资料当时的实际到达时间。
- [计数差异](out/count_audit.csv) 另指 K 线与永续首笔档案附带的笔数不一致。完整首笔档案的 1,578,240 分钟中有 239 分钟分歧，特征窗口内有 67 分钟，涉及 [3 个候选](audit/windows.csv)。测试发出前均无分歧。仅前两个候选实际进入第 6 块训练，第三个不满足原训练有效性。模拟剔除影响后，P、N 各有 104 个分数变化，最大绝对变化约 0.00496 和 0.00698。497 个时点四个判断方案均未变化。未对分歧成因作假设。

## 训练与独立复核

每 3 个月滚动，按 LC05 原多空分开训练，各自只用前 6 个月并隔离末 7 天。第一段测试从 2025 年 6 月起。预测发出时只用 T 之前已经结束的分钟，未加入等待。目标最晚在 T+36 分钟内成熟。[账本](out/fit.csv) 每组有效 1,304 至 1,669 行。每种模型累计 17,595 行次，因入出缺失排除 3 行次，训练窗口有重叠。分数不代表经校准的概率。预案、代码与全部方向先于本轮计分推送。

- [独立拟合](fit-check.json) 重新构造候选、两方向矩阵与标签，采用增广最小二乘，锁表 19 列一致。[敏感性复核](audit-check.json) 确认两个训练行次和剔除后的全部预测。首次敏感性验证误要求 CSV 保留十位尾零，例如 t=1749189300000 的 −0.033028896。P 有 60 个、N 有 52 个字符串未通过，方向差为零。复核者改为十进制数值与浮点同时精确相等，无容差。已锁结果未改，复核差异归零。
- [价格复核](price-check.json) 分别重建第一笔、双档方向、提前标志、资金费与漏报。11 种方法共 10,934 条路径，66 行波段表，最大净额误差小于 3×10⁻¹⁴ bp。有效首笔须该分钟有量、无异常、笔数为正、等于开盘且偏移小于 10 秒。独立核算资金费按入价后至出价时止。另将 LC06 out/paths.csv（SHA-256 为 0c3ae6db0ca241caf61b15193d3c306d05c9704dbe56d09f74ca5c0a128be2b4）自 2025-06 起旧七组按 t、model、lag 排序，6,958 行逐字段一致。
- [统计复核](stats-check.json) 独立核对全期、末半年、逐月、改向、44 个区间和条件分配尾概率。[上界复核](rank-check.json) 以双档命中数差和总和构造第二套算法，对照主实现的非支配命中数对，8 组结果均一致。不同复核者先看预案、旧协议和输入格式，模型与敏感性复核由同一位执行。共享数据、已用过的历史和部分既有验证逻辑，未做异模型盲测。
- [工作流草稿](gate-check.json) 中工作流 A 对应本轮 N、B 对应 P，覆盖 1,988 条价格记录。沿用现有入口，不改永久案例或 CI。[故障试验](challenge-check.json) 在临时副本注入未来特征、隔离期不足、漏慢档、入价迟到、漏扣成本和伪造命中，逐一验证错误码。通过完整性检查不等于通过研究目标。

## 离线命令

Linux、Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、Git、Node 24、GNU coreutils。准备上述三处输入，NEW_DIR 需尚不存在。在含完整 Git 历史的干净检出根目录运行。

```sh
D=research/shared/v23/ticket-size
bash "$D/replay.sh" "$BARS" "$ARC" "$ZIPROOT" "$NEW_DIR"
python -B research/shared/v23/workflow/run.py --base ac53ad846f7300a49804f6ac922b1230b519d9a5 --expect-head "$(git rev-parse HEAD)"
```

完整复跑包括 15 项专项测试、原始月包核对、模型和计分、输入敏感性、上界、五份复核报告与工作流草稿及负例。对比所有输出表与七份 JSON 的字节。仓库准确提交检查另验既有工作流。
