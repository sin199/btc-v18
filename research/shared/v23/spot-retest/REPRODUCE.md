# LC04 复现与核对

只对已公开的历史行情做模拟，未打开新前瞻。基于 research/shared 的 9caf2c6 新增本目录。这里有弃权和各自不同的样本规模，使用实验专用校验。没有把它登记成工作流要求的全量配对案例。

## 数据

沿用 [RF01 取数与校验](https://github.com/sin199/btc-v18/blob/a232a4d9a2e0117a5302c4a92922b488d669e859/research/shared/v23/receipt-flow/REPRODUCE.md) 的历史资料。BARS 指已核验的 perp.npy 与 spot.npy 所在目录。ARC 指 [公开归档](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes) 的 research/shared/direction-regimes。只用 index_gap/rank-market/first.npz、onset_clock/settlements.csv、premium/market/waves.csv.gz。五份 SHA-256 固定在 [data.py](data.py)。本轮重读已有行情副本，按指纹逐一核验，未重新下载全量历史。

分钟柱起于 2021-12-01 UTC，0 至 5 列依次为开高低收、总量、主动买量。价格为整数美分，同市场计算量比。首笔时钟起于 2023-12-01，成交数须大于零、无异常、分钟有量、首笔价和开价一致、偏移小于 10 秒。资金费事件按实际入价时刻之后至实际出价时刻止计入。entry_ms 与 exit_ms 为相对名义分钟的非负毫秒偏移。首触比较用整数交叉相乘。

测试区间共 210,233 个五分钟网格点，60 个存在输入缺口。15,476 个合格形态经统一冷却后保留 7,649 个，分季度统计见 [grid](out/grid.csv)。训练按侧别分为 16 组，每组 1,778 至 2,090 条，缺标签数均为零。最短训练末时点到测试块相隔 10,130 分钟，长于 7 日且覆盖最长 35 分钟加 10 秒的标签成熟期。只让已成熟的历史进入后续季度。开局冷却继承自训练期，未在测试块间重置。

## 从固定版本复跑

Linux、Python 3.12.14、NumPy 2.3.5、pandas 2.2.3 和 GNU coreutils。先按上文取得输入。使用绝对路径，工作目录须为新目录。从本目录运行以下命令。

```bash
work=$(mktemp -d)
bash replay.sh "$BARS" "$ARC" "$work/recheck"
```

复跑会先检查模型、锁定表、计分、结果、复核与诊断清单，再执行 11 项实验边界测试。重新计算训练和选择并逐字节核对，之后才运行计分。已从 GitHub 重新克隆 21ab8b3，使用相同历史输入，13 个 CSV 和三份独立报告逐字节相同。不同数学库可能造成浮点尾差。工作流验收使用完整提交历史，从仓库根目录执行以下命令。

```bash
python -B research/shared/v23/workflow/run.py --base 9caf2c64fdec5ea05f0273ec1e4f0e254a13c105 --expect-head "$(git rev-parse HEAD)"
```

## 独立复核的范围

- [选时](fit-check.json) 由另一个实现独立逐窗口构造特征，以增广最小二乘重建岭回归。全部时点、多空、三个分数和去留完全一致。[训练表](out/fit.csv) 存每块参数、阈值与样本数。
- [送达](path-check.json) 独立从历史首笔、分钟柱和资金费记录重算 15,298 条路径的入价、出价、时钟、命中、严格成功、费用，以及 24 组波段统计。金额类最大差小于 1e−12 bp。
- [统计](stats-check.json) 核对 24 行汇总的 168 个字段、8 个区间的 24 个字段。复用同一批行情和预案，独立程序不能证明数据供应无误。不同实现由分开的 Agent 编写，未做异模型盲审。
- [事后归因](attrition.py) 对收到前已触线、超时、反向先触、时间不足和终点反转依次归类。[收到前路径](receipt_split.py) 另从原始柱重建 fresh 状态，最后只取收到的首笔，不读收到分钟的后续高低。两表用于解释，没有重选信号。

## 提交记录

- [预案 f3910b1](https://github.com/sin199/btc-v18/commit/f3910b1dd2dc907305c0991b727892955d3dc3f1)
- [模型与测试 318b668](https://github.com/sin199/btc-v18/commit/318b668b2884268446710a678e8def8161a0d7ac)
- [锁定全部预测 329b37c](https://github.com/sin199/btc-v18/commit/329b37c17a581e4c52959149782ee478b8ceb5f7)
- [计分代码 192daa9](https://github.com/sin199/btc-v18/commit/192daa980b5218cc67e6984b69ce551033227248)
- [主结果 8b6cf59](https://github.com/sin199/btc-v18/commit/8b6cf595979338b0d88e0f2728b8a59ddcaeff71)
- [独立复核 b0debd4](https://github.com/sin199/btc-v18/commit/b0debd4cb213dd409e67c77eec7e46976fae2beb)
- [事后诊断 1e453f9](https://github.com/sin199/btc-v18/commit/1e453f9c44f6a4fa8d5f7d19b846fa80f644c668)
- [隔离重放 21ab8b3](https://github.com/sin199/btc-v18/commit/21ab8b3aff0f459dfa28cb2935fecc41e5fd94bd)
