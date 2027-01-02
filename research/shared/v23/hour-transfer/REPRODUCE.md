# LC11 与 LC11N 复算

基于 [research/shared 的 d05c4ca](https://github.com/sin199/btc-v18/commit/d05c4cabe9b2307a349d442a3e445176aca9bcd1) 建立独立研究分支 research/v23-hour-transfer-d05c4ca。只新增 research/shared/v23/hour-transfer。共享分支 B14 的实验、旧记录及未开放样本保持原状。本轮按用户范围只交付研究仓库，未同步看板。

## 分阶段证据

- LC11 [预案 d69ce45](https://github.com/sin199/btc-v18/commit/d69ce457881469cd46a5cf3e7e84d29623f92c3e) · [模型接口 14814fa](https://github.com/sin199/btc-v18/commit/14814fa7061f8f844b20d2ef6fdd09e6a2c073c4) · [方向锁 5b544ae](https://github.com/sin199/btc-v18/commit/5b544aede82f20cec821de291b39e9353b9e3bc2) · [论文核算 dbac794](https://github.com/sin199/btc-v18/commit/dbac79478c721a47001de0997790e4c930954ff7) · [精度修正及结果 013b8e2](https://github.com/sin199/btc-v18/commit/013b8e29e71df852b8d16110c9c72fc625ff5bd7) · [永续计分 0221825](https://github.com/sin199/btc-v18/commit/0221825f135cd0c2487c1361351673588c30f5bd) · [结果 31d97ff](https://github.com/sin199/btc-v18/commit/31d97ff7533e5d4a162b5a5a141694ef137a4252) · [独立复核 7a178c5](https://github.com/sin199/btc-v18/commit/7a178c51797bc3b08d6dc9c4728b39fedc5d17c9)
- 事后拆解 [补充问题 3a261e9](https://github.com/sin199/btc-v18/commit/3a261e9dcd9e26dc94fd27bd35e4ea31d7a5eb7a) · [两种算法 6b6df6b](https://github.com/sin199/btc-v18/commit/6b6df6b93eb63015ad680747876c8ca182129862) · [窗口拆解及上限 e686a2d](https://github.com/sin199/btc-v18/commit/e686a2d2bb5ade8c124b9cac5989aaa0835d60d7)
- LC11N [预案 12218fd](https://github.com/sin199/btc-v18/commit/12218fd3864ab78e24e1a9433577aa1b9ddb6a58) · [拟合 f3d9f58](https://github.com/sin199/btc-v18/commit/f3d9f5845716ac652c9cd3fbdb31947cfac2a297) · [逐月系数和方向锁 9b41eef](https://github.com/sin199/btc-v18/commit/9b41eef71669400951bcae24a5a8f003e9597d8d) · [计分 b13602a](https://github.com/sin199/btc-v18/commit/b13602ae28e1950662a4fe482755cc6532e8c1f8) · [结果 a087e75](https://github.com/sin199/btc-v18/commit/a087e755056d68c4ebf5dd519dd180d03a19209d) · [第二实现 4dec271](https://github.com/sin199/btc-v18/commit/4dec271ef3bcdfa0d1aeee3d8cde7eac7a2a6925)

## 输入

1. PAPER 指向 [MFE230P 固定提交的 results](https://github.com/Shivesh777/MFE230P/tree/71ea71d4676936626c7274a6374de514503b6472/results)。只需 [PAPER.sha256](PAPER.sha256) 所列 8 份预测及扩展表。读取存档，不运行上游代码。参考[论文 v1](https://arxiv.org/pdf/2612.18797v1) 第 3、6.9 节。作者的[时钟及训练切分](https://github.com/Shivesh777/MFE230P/blob/71ea71d4676936626c7274a6374de514503b6472/btcml/data.py)、[预测阈值](https://github.com/Shivesh777/MFE230P/blob/71ea71d4676936626c7274a6374de514503b6472/btcml/run.py)、[其他预测时长](https://github.com/Shivesh777/MFE230P/blob/71ea71d4676936626c7274a6374de514503b6472/btcml/extra.py)供审计。
2. BARS 存放按 [RF01](https://github.com/sin199/btc-v18/blob/a232a4d9a2e0117a5302c4a92922b488d669e859/research/shared/v23/receipt-flow/REPRODUCE.md) 制备的 perp.npy、spot.npy。ARC 为 [direction-regimes](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes)，复跑只需 index_gap/rank-market/first.npz、onset_clock/settlements.csv、premium/market/waves.csv.gz。五份资料的校验值在 [data.py](data.py)。
3. ZIPROOT 存放 [74 份币安月包](archive.csv) 与网址后缀 .CHECKSUM 的配套校验文件。文件名示例为 perp-2023-11.zip 和 spot-2023-11.zip，校验文件各加 .CHECKSUM，内部原名保留。2023 年 11 月到 2026 年 11 月，共 3,242,880 根分钟线。时间、四价、总量、主动买量及笔数与数组逐行核对，未缺分钟，有 225 行零量。现货从 2025 年起用微秒时间。价格为美分整数。
4. source 下两份时点表分别取 [LC09](https://github.com/sin199/btc-v18/blob/42523f7fe1ba7b5b0cf45a99c02bd9b499747bf1/research/shared/v23/joint-lead/out/calls.csv) 和 [LC10](https://github.com/sin199/btc-v18/blob/a45158dab62a34bdd7bd0d69b68eb7489bf367c8/research/shared/v23/inner-clock/out/calls.csv)，核对 [INPUT.sha256](INPUT.sha256)。复用 LC10 的行情读取和路径标准。未重新拟合旧模型。

## 时间与计分

- 论文开发期为 2019–2022，报告的样本外分数覆盖 2023 至 2026 年 12 月初，最后一季不完整。原始滚动方案以季度为测试块，前 365 日训练，内层最后 20% 做验证。训练标签终点严格早于下段起点。扩展窗口取自 2017 年。LC11 只核算预存分数、季度、时间映射和价格标签，不能证明每次训练执行均合规，也不能确认当时能实时取得模型输出。
- [LC11 方向锁](out/locked.csv) 的 O 为该组原方向，P、R 为 1 小时树模型、岭回归，Q 为 4 小时树模型，D、E 为 24 小时滚动、扩展树模型，L 为延后一小时的 P，V 为上一小时现货反转。J、X 在报出时取最近已收整点，H、K 为整点，O 等于 V。K 仅用前 2,160 个小时的分数定门槛。按 0.5 归跌切分。现货复算平价归跌，永续主表平价算错，排序表排除平价和缺价。
- LC11N 每月重训时仅使用距月初 365 到 7 天前的整点，最后一个标签在隔离期前成熟。48 个二项逻辑模型，24 个重叠滚动训练窗共 206,105 行次，排除 103 行次缺价。阈值只依赖当前系数和过去 720 小时的特征分数。探索历史已经使用过，分数过线没有上线含义。[训练账本](native/fit.csv) · [整点方向](native/predictions.csv) · [方案](NATIVE.md)
- 首笔必须无疑点、有成交、与开盘同价且在分钟开始后不足 10 秒。完整 1,578,240 分钟内汇总笔数与分钟线不符 239 次，测试段 144 次全部标记，涉及 8 条取价路径，均未作为有效价格。共 18,803 个唯一时点和 37,606 个延迟路径，缺价 10 条。[质量核查](audit/sources.csv) · [逐路径](out/quotes.csv)
- 以实际首笔时间计入起点之后、终点及之前的资金费，正费率多头付、空头收。以入价折成基点，另扣固定 14 或 30 bp 双边成本。并未测量网络、手机送达或排队成交。严格提前按路径首触的分钟保守判别，第 5 分钟首笔过早及同根双触均不给严格命中。波段使用归档中的事后触线与锚点，仅计算漏报。
- 区间按发报日保留 730 个 UTC 日，所有方案共享 10,000 组循环七日块抽样，种子 2411，第 105 块取两日。报告双侧 95% 分位数，无多重比较修正。重叠时点和两档不作为独立重复。

## 核查范围

[外部复核](external-check.json)、[路径复核](price-check.json)、[统计复核](stats-check.json)由分开编写的实现核对。分别重算了门槛与作者分数、单笔路径和资金费、48 行改判、180 行波段及 50 个区间。初次复核 1 小时岭回归对数损失为 0.690799730263311 与 0.6907997325712699，原因是 float32 概率在不同实现中的舍入。统一先转双精度后以原 1e−10 容差重测，锁定预测及其他指标不变。主实验的细分月表、年龄、近半年及永续 AUC 随整套复跑比对，不声称全部经过另一实现重算。

[窗口与上限复核](diagnostic-check.json)和[重训复核](native-check.json)均为本轮另外编写的计算路径，未作异模型匿名盲审。前者逐时重做窗口、枚举 527 种保留数量，并在小样本穷举子集。后者逐时重建特征、首笔和目标，检查凸目标一阶条件，最大绝对梯度约 1.1×10⁻¹²。分数与门槛最大差约 10⁻⁹，所有方向和发送标志一致，重新核算 8 个区间、月表、多空、近半年及波段。没有开启新的前瞻样本。

## 完整复跑

Linux、Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、scikit-learn 1.8.0、DuckDB 1.4.4、GNU 工具、Node 24。参考环境用于逐字节复跑。使用仓库根目录和一个不存在的仓库外 NEW_DIR。

```bash
V=research/shared/v23
bash "$V/hour-transfer/replay.sh" "$BARS" "$ARC" "$ZIPROOT" "$PAPER" "$NEW_DIR"
python -B "$V/workflow/run.py" --base d05c4cabe9b2307a349d442a3e445176aca9bcd1 --expect-head "$(git rev-parse HEAD)"
```

第一条校验各阶段摘要，执行 15 个测试，重建方向后先比对两份预测锁，再计分并逐字节比对表格和五份核查报告。第二条要求干净工作树、完整 Git 历史及 [V23 工作流](../workflow/README.md) 依赖。它回归已登记案例。本研究有缺价，外部档案也无法证明七日训练隔离，未按全量可定价案例登记，没有补造训练时间。
