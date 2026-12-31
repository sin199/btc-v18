# LC06 交接及复跑

独立分支 `research/v23-volume-location-fd668e6` 基于 research/shared 的 fd668e62a69c0de97d92c522f234561c64afd806。仅增加 volume-location 子目录。历史研究，不操作账户、实盘、线上服务、看板、Muse、未开放封存或其他窗口的记录。

[主预案](https://github.com/sin199/btc-v18/commit/eaa166720b390942e041298992489d72e317d832) · [实现](https://github.com/sin199/btc-v18/commit/b4c05d5095135c92c0f5b70cc182a20c9a356c63) · [锁预测](https://github.com/sin199/btc-v18/commit/72686fdb873a4d30113896c8dad8e84500814edf) · [评分程序](https://github.com/sin199/btc-v18/commit/859a8f61c1b84eed336273266ce7130fbe1f2d9f) · [主结果](https://github.com/sin199/btc-v18/commit/817527911e241e113b005803a0a56033ab10c912) · [分项复核](https://github.com/sin199/btc-v18/commit/4c9227d717a00e9e330dda24091bad4e9d40ef53) · [追加投票问题](https://github.com/sin199/btc-v18/commit/acabe8709b0107efdb8d55f41e71c7fcbceb9b09) · [上界算法](https://github.com/sin199/btc-v18/commit/9da3309b6391dc2c1a04f08387d3676643923612) · [投票结果](https://github.com/sin199/btc-v18/commit/554daf02ec37fe99986baa377dbcb72e1b9cd96c) · [独立上界及工作流](https://github.com/sin199/btc-v18/commit/1215101590580a1e8f99ddc15f705f237fdfb2d8) · [负例及复跑](https://github.com/sin199/btc-v18/commit/8d39c3f4e9902026f7563d6f4e39e0f25cd193de)

## 输入和时间隔离

使用既有校验缓存，未重新下载全部行情。BARS 放 Binance BTCUSDT 的 perp.npy 和 spot.npy，见 [RF01 来源与生成方法](https://github.com/sin199/btc-v18/blob/a232a4d9a2e0117a5302c4a92922b488d669e859/research/shared/v23/receipt-flow/REPRODUCE.md)。两份分钟表从 2021-12-01 UTC 开始，整数美分。ARC 指 [历史归档](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes)，只读取 index_gap/rank-market/first.npz、onset_clock/settlements.csv 和 premium/market/waves.csv.gz。五份输入按 [data.py](data.py) 校验 SHA-256。入出首笔须无异常、有量及笔数、价格等于分钟开盘且延迟在 [0,10000) 毫秒。

[输入清单](INPUT.sha256) 中 data.py、events.py 和 source/lc05_calls.csv 分别原样取自 [LC05](https://github.com/sin199/btc-v18/tree/ba231069403a91486c62e10b09d5a650918780f5/research/shared/v23/before-touch) 同名模块和 out/calls.csv。已对照 Git 对象。原预测仅提供冻结时点与基线方向，无结果标签。计分后另将旧 out/paths.csv（SHA-256 为 e89a2cdb572f2e3481aed7d4d62eff812f887b3112e3606e9bce2cc0d08e75f8）中的 A、D、F、G 按 model,t,lag 与本轮排序比较。5,360 行逐字段一致。

[候选](out/grid.csv) 由 315,641 个五分钟时点得到 63,542 个符合边界条件的时点，连续冷却后 18,334 个，其中测试期 12,135 个。按 [预案](PLAN.md) 在八个不重叠测试块前，分别用前四个季度扣除末七天拟合。每个训练时点最迟在 36 分钟内有结果。训练窗可重叠，允许较早测试期的已知历史进入后续训练。[训练账本](out/fit.csv) 中每模型每组有效 2,857 至 3,208 个时点。按单模型累计 48,225 个训练行次，窗口缺失 37、标签缺失 12、两者重合 4，实际排除 45 行次。670 个测试信号均无缺窗或缺价。

## 复核范围

- [预测复核](fit-check.json) 从分钟和首笔独立重建网格与模型，核对旧测试候选和新预测的 15 列，分数按预案精度一致。
- [路径复核](price-check.json) 从行情、资金费与波段重建 9,380 条方法与延迟组合以及 42 行波段表。首轮因 paths.csv 的 t、model 两列顺序与 LC05 相反，在表头校验停止。复核者只调整了表头顺序，保留原始输出、标准和全部字段。复核后最大净额误差小于 3×10⁻¹⁴ bp。多方法共用同一批 670 条预警。
- [统计复核](stats-check.json) 覆盖全期、末半年、逐月、翻转、28 个区间及逐时点选择上界。730 天配对循环块重抽 10,000 次，包含静默日，未出现空分母。未做多重检验校正。
- [追加复核](vote-check.json) 用可达命中数对的非支配集合与精确分数复算 [投票结果](vote.csv)，和主算法的稠密动态规划逐行一致。四个复核程序分别由未读取本轮主实现与输出的 Agent 按预案编写，沿用部分旧版独立验证逻辑。使用同一历史数据，未作异模型盲测。
- [工作流试跑](gate-check.json) 使用现有 V23 gate.py 的草稿入口，工作流 A 映射本轮 V、B 映射 U，均不等待额外一分钟。核对 2,680 条配对记录。未登记受锚保护的新案例，未修改现有检查或 CI。[六个故障](challenge-check.json) 只注入临时副本，校验精确拒绝原因。检查程序通过与模型达标分开记录。

## 命令

Linux、Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、GNU coreutils。仓库检查另用 Git 和 Node 24。先准备 BARS 和 ARC 输入目录，NEW_DIR 须尚不存在。

```sh
D=research/shared/v23/volume-location
bash "$D/replay.sh" "$BARS" "$ARC" "$NEW_DIR"
python -B research/shared/v23/workflow/run.py --base fd668e62a69c0de97d92c522f234561c64afd806 --expect-head "$(git rev-parse HEAD)"
```

脚本验证输入和各阶段摘要，运行 14 个单元测试，重建预测、账本、逐笔价格与汇总，再逐字节比较各 CSV 和六份 JSON。准确提交检查另在干净检出、含基线和工作流信任历史的仓库根目录运行。
