# LC10 复算与审计说明

从 [research/shared 基点](https://github.com/sin199/btc-v18/commit/dc6ee86e882724e8ccb85549b87a06f79b7707fb) 建立 research/v23-inner-clock-dc6ee86。只新增 research/shared/v23/inner-clock。未修改旧实验、前瞻封存、共享分支、main、看板或部署。

[预案](https://github.com/sin199/btc-v18/commit/e5e114b21ebcf2bafc1f5109eec197fc0fb1062a) · [模型与输入](https://github.com/sin199/btc-v18/commit/9f0fac83d96f4c4cfd774644f6b6720584bd4d1d) · [预测锁](https://github.com/sin199/btc-v18/commit/883ffa9e60ea930e8ed1b1e0de83228e52dd6379) · [计分](https://github.com/sin199/btc-v18/commit/e52adf6293e8c1bbfa303eb3a922225f0ecce66a) · [主结果](https://github.com/sin199/btc-v18/commit/ae0413d449404d5d4d8e2ca7bc9f9b2d56d46915) · [独立复核](https://github.com/sin199/btc-v18/commit/a84cba33866e8f45cd6bcd2ffc673e434acfa0fd) · [补充预案](https://github.com/sin199/btc-v18/commit/3bf2b06bf50f6ed66a119e48ec6f4683ca385475) · [机会分解](https://github.com/sin199/btc-v18/commit/0cd0dfa570bfaf841e9cfb4485fa868efc8438a8) · [补充结果](https://github.com/sin199/btc-v18/commit/ad3d4c4712248c9d29eaae82e51f4a9883f2019f) · [独立求界与复跑](https://github.com/sin199/btc-v18/commit/b10c2311a16dc8674d678427108d80cc6898e8c2)

## 公开资料与时间边界

1. [LC09 固定版本](https://github.com/sin199/btc-v18/tree/42523f7fe1ba7b5b0cf45a99c02bd9b499747bf1/research/shared/v23/joint-lead) 的 data.py、events.py、source_check.py、archive.csv、SOURCE.sha256 和 out/calls.csv 按 Git 对象取原件。最后一个保存为 source/lc09_calls.csv，只在计分时复用 A、J 的预测，未用于中部训练或选择。[输入摘要](INPUT.sha256) · [本轮预测锁](LOCK.sha256)。
2. BARS 包含按 [RF01 文档](https://github.com/sin199/btc-v18/blob/a232a4d9a2e0117a5302c4a92922b488d669e859/research/shared/v23/receipt-flow/REPRODUCE.md) 制备的 perp.npy、spot.npy。ARC 为[历史归档](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes)，只需 index_gap/rank-market/first.npz、onset_clock/settlements.csv、premium/market/waves.csv.gz。五份原件按 [data.py](data.py) 检验 SHA-256。
3. ZIPROOT 放[原始月包](archive.csv)和网址末尾加 .CHECKSUM 的原始校验文件。本地名示例为 perp-2023-11.zip、spot-2023-11.zip，校验文件在本地名后追加 .CHECKSUM，内部原名不变。复用公开行情缓存，核对 2023 年 11 月至 2026 年 11 月共 74 个文件、3,242,880 行。两市场分钟时间、开高低收、总量、主动买量、笔数与数组一致，无缺分钟，225 行零量。价格乘 100，永续和现货数量分别乘 10³ 和 10⁸。2025 年起换算现货微秒时间戳。
4. 永续首笔资料与 K 线的成交笔数字段在完整 1,578,240 分钟中有 239 分钟不一致，测试期 144 分钟。保留原首笔有效性约定，需无疑点、有成交、价格等于开盘且在该分钟前 10 秒。模拟发送后 2、5 分钟的首笔与各自 30 分钟后的首笔，价格缺失和平价算错，缺价不进净均值。计资金费采用实际首笔时刻左开右闭。没有测量实际手机延迟或成交冲击。
5. 每五分钟 T 只用 [T−65 分钟,T) 的已收行情。完整网格 315,641 个，中部原始候选 110,755 个，独立一小时冷却后 19,565 个。2023 年 12 月起每三个月一块，后八块测试。每块用前一年中的头九个月减末七天训练，最近三个月减末七天仅按分数校准。标签最迟 T+36 分钟成熟。滚动拟合有效 38,211 行次，缺价排除 8 行次。按贴近上、下沿分组，分别预测多空。训练窗口有重叠，行次不能视为独立样本。各块校准发送 72 条，测试不补量。[训练](out/fit.csv) · [门槛](out/thresholds.csv)。

## 覆盖与限制

独立 Agent 按预案及上轮核算程序实现复核，编写时不查看本轮主实现和得分。各程序使用相同历史资料和公开的方案标识，没有跨模型匿名双盲或新的市场样本。

- [预测复算](check_fit.py) 用五分钟分组、增广最小二乘及定点排序复算内侧 12,821 行 18 列，[零差异](fit-check.json)。外侧直接锁定 LC09，训练复核见[原报告](https://github.com/sin199/btc-v18/blob/42523f7fe1ba7b5b0cf45a99c02bd9b499747bf1/research/shared/v23/joint-lead/fit-check.json)。
- [独立定价](check_paths.py) 重建两组时钟、入出价、费用和波段。两组无共有候选。11,354 条路径无缺价，净值最大误差小于 3×10⁻¹⁴ bp。[报告](price-check.json)。主程序另用 [waves.py](waves.py) 从永续分钟重建 10,314 个波段，核对方向、锚点与触线时刻。波段标签只参与事后核算。
- [统计复核](check_stats.py) 重做分侧、末半年、逐月、同点改向、波段交并和 99 个区间。[报告](stats-check.json)。含静默日的 730 个 UTC 日，循环七日块，末块两日，所有方案同抽 10,000 次。未校正大量历史研究和多重比较。
- [事后机会分解](room.py) 与[独立求界](check_room.py)分开计算。[报告](room-check.json) 涵盖 5,677 组双档路径和 16 个整数规划。若两档均对 b 次，仅快档对 f 次，仅慢档对 s 次，固定保留 k 条，最大较小命中数为 min(k,b+f,b+s,floor((k+b)/2))。小样本穷举和独立整数规划交叉验证。不同模型共用的时点不能当成独立市场重复。
- 在 [V23 工作流](../workflow/README.md) 的离线草稿中，把新方案 X 和纯方向 B 分别映射为 A、B。716 个时点共 2,864 条取价路径。[结果](gate-check.json)与[六类故障注入](challenge-check.json)可复算。只在临时副本中改变特征时间、训练隔离、慢档、取价延迟、费用、命中标记，核对预期拒绝原因。没有登记或改写其他冻结案例。

## 完整复跑

在仓库根目录设置 BARS、ARC、ZIPROOT 与一个仓库外不存在的 NEW_DIR。参考环境为 Linux、Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、Node 24 和 GNU 工具。逐字节比对依赖数值库和序列化环境一致。

```bash
V=research/shared/v23
bash "$V/inner-clock/replay.sh" "$BARS" "$ARC" "$ZIPROOT" "$NEW_DIR"
python -B "$V/workflow/run.py" --base dc6ee86e882724e8ccb85549b87a06f79b7707fb --expect-head "$(git rev-parse HEAD)"
```

第一条校验分阶段清单，运行 15 个单测，从市场输入重建预测并先核对锁，再比对主结果、补充表和四份独立报告。第二条需干净检出及完整 Git 历史，精简检出时需含本目录和[工作流所列依赖](https://github.com/sin199/btc-v18/blob/dc6ee86e882724e8ccb85549b87a06f79b7707fb/.github/workflows/v23-research.yml)。
