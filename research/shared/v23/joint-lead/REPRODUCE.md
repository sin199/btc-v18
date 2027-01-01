# LC09 复算与证据

从 [research/shared 基点](https://github.com/sin199/btc-v18/commit/7416e8dc4de9c7db4f52d8c6173beb3cb2e12a0f) 新建独立研究分支 research/v23-joint-lead-7416e8d，仅新增 research/shared/v23/joint-lead。共享线上的 C11、方向置信度和其他 Agent 的工作均保持原状。未访问未开放样本。

[预案](https://github.com/sin199/btc-v18/commit/d8c4202e9044d9cd999aebe3eba944f4ab88d210) · [模型与数据](https://github.com/sin199/btc-v18/commit/ccefc2512a6676393db826f586582503ad37a29d) · [锁定预测](https://github.com/sin199/btc-v18/commit/c2a9c8cc73edc07a92a309085c74a5d5a02ab51a) · [计分代码](https://github.com/sin199/btc-v18/commit/441b6523f4b18973022c5cfc39907a0e461f2ec2) · [主结果](https://github.com/sin199/btc-v18/commit/b4c13679cb7c77e87b4e41dc4ca4f75e3ec21580) · [独立复核](https://github.com/sin199/btc-v18/commit/8ad5d0de510d3670a97e61e9a457a489ccefa03f) · [追加上界预案](https://github.com/sin199/btc-v18/commit/01e85b36530209ce43fd8c9cb15b86681f3b81b7) · [求界实现](https://github.com/sin199/btc-v18/commit/7ea266e8d7884c8ece73f20fa847dd03d6944bd8) · [上界结果](https://github.com/sin199/btc-v18/commit/21299d6692f4c04597efde52bd9b99aeeb640ca1) · [整数规划验证](https://github.com/sin199/btc-v18/commit/d11781ddaa6c8877bf82841cc360d0ddf5c8e197) · [波段重建与复跑](https://github.com/sin199/btc-v18/commit/60a67c237ea6cf429c1ffa5bd332bd240a200a3d)

## 资料

- [LC08 固定版本](https://github.com/sin199/btc-v18/tree/7512464bb63b06edc9f447d1b0a29179755fb69e/research/shared/v23/silent-clock) 的 data.py、events.py、source/lc05_calls.csv、source_check.py、archive.csv 和相应两份校验清单原样保留。LC05 锁仅用于核对。[输入摘要](INPUT.sha256) · [月包证据](SOURCE.sha256)。
- BARS 指向 perp.npy、spot.npy 的目录。参照 [RF01 数据说明](https://github.com/sin199/btc-v18/blob/a232a4d9a2e0117a5302c4a92922b488d669e859/research/shared/v23/receipt-flow/REPRODUCE.md)。ARC 指向[历史资料](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes)，只用 index_gap/rank-market/first.npz、onset_clock/settlements.csv、premium/market/waves.csv.gz。五个 SHA-256 固定在 [data.py](data.py)。
- ZIPROOT 需要 [74 份交易所月包](archive.csv) 和各自链接末尾追加 .CHECKSUM 的校验文件。缓存名形如 perp-2023-11.zip、spot-2023-11.zip，对应校验名追加 .CHECKSUM，内部文件名保留原样。核对已有缓存的 SHA-256、时间戳、顺序、行数。2025 年起现货用微秒。价格乘 100，永续和现货数量分别乘 10³、10⁸。2023 年 11 月至 2026 年 11 月合计 3,242,880 行，开高低收、量、主动买量、笔数与数组一致。没有缺分钟，225 行零量，零量未填为有效成交。
- 永续首笔档案额外的成交笔数与 K 线笔数在完整 1,578,240 分钟里有 239 分钟不同，测试段 144 分钟。沿用原首笔有效规则，包括无疑点、分钟有成交、首笔匹配开盘、延迟在 [0,10) 秒。M 在 2025-01-29 01:00 UTC 发出的一条两档终价都被原件标为可疑，两档计错，净额均值各少一行。其他方案无入出缺价。价格用有效首笔代理，未实测通知延迟、下单或撮合。

## 时序与复核

1. 每五分钟使用 [T−65 分钟,T) 的闭合数据，保留首个合格时点后冷却一小时。测试覆盖八个三个月块，每块用此前九个月扣末七天拟合，最近三个月扣末七天只做无标签校准。标签在 T+36 分钟内成熟。滚动拟合有 35,938 行次，另排除缺价 9 行次。四种选时方法各块校准均发 72 条，测试无补量。见[拟合记录](out/fit.csv)、[各块门槛](out/thresholds.csv)和[预测锁](LOCK.sha256)。
2. 由独立 Agent 按预案和上轮复核代码分别实现四个复算程序，编写时未查看本轮主实现和得分。主程序与复核共用历史资料。并非跨模型双盲实验，也无新的独立市场样本。
3. [预测复核](check_fit.py) 重建五分钟网格和训练，使用增广最小二乘与整数化分差排序，对照 LC05 和 LC09。[新预测 21 列零差异](fit-check.json)。[价格复核](check_paths.py) 从原定价资料重做 12,502 条路径、资金费、方向、提前量与漏报，[最大净额误差低于 3×10⁻¹⁴ bp](price-check.json)。[统计复核](check_stats.py) 检查 54 组总计、54 组末半年、432 组逐月、10 组同点改判与 80 个区间，[报告](stats-check.json)。七日块循环重采样 10,000 次，同一组 UTC 日对所有方案配对。未校正多重比较。
4. [补充核算](trace.py) 按历史归档的原两段起点分别从分钟重建波段，对齐全部 10,314 个锚点、触线与方向，另以集合运算核对 24 行时点交并统计。事后锚点未作为模型输入。
5. [上界算法](limits.py) 对固定 k 优先保留两档都对的时点，剩余尽量平衡单档命中。若双对数为 b，单快、单慢分别为 f、s，最大较小命中数为 min(k, b+f, b+s, floor((k+b)/2))。再枚举双对数量，强制满足两档命中下限，优先放入 ready 的机会。小规模穷举对照见 [test_limits.py](test_limits.py)。[独立程序](check_limits.py) 在两档命中与到达状态形成的八个格子上做整数优化，[35 项一致](limits-check.json)。
6. J 与 A 不同刻，仅将同一 711 个时点的 J 和 O 映射为 V23 草稿门中的 A、B，共 2,844 个计价行。[离线检查](gate-check.json) 核对证据，未登记为冻结案例。[六项故障注入](challenge-check.json) 在临时副本中分别验证未来特征、隔离不足、缺慢档、取价越界、少扣费用和虚报命中。未操作账户、看板、部署或 Muse。

## 运行

仓库根目录执行。参考环境为 Linux、Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、Node 24 和 GNU 工具。输出需为仓库外尚不存在的目录。摘要和逐字节重放依赖数值库和序列化版本。

```bash
V=research/shared/v23
bash "$V/joint-lead/replay.sh" "$BARS" "$ARC" "$ZIPROOT" "$NEW_DIR"
python -B "$V/workflow/run.py" --base 7416e8dc4de9c7db4f52d8c6173beb3cb2e12a0f --expect-head "$(git rev-parse HEAD)"
```

第一条校验清单、10 个单测、74 个月包，先重建预测锁，再比对全部输出和独立报告。第二条需要完整 Git 历史和干净检出。精简检出的依赖见[基点工作流](https://github.com/sin199/btc-v18/blob/7416e8dc4de9c7db4f52d8c6173beb3cb2e12a0f/.github/workflows/v23-research.yml)，另需本实验目录。
