# LC05 数据、复核与复跑

在 research/shared 的 fd668e6 上只增加 before-touch。使用专用验证器处理弃权与不同样本数，未将本轮加入要求全量配对的工作流归档。既有失败、前瞻资料、账户和线上系统保持原状。

## 数据

沿用 [RF01 公开资料处理说明](https://github.com/sin199/btc-v18/blob/a232a4d9a2e0117a5302c4a92922b488d669e859/research/shared/v23/receipt-flow/REPRODUCE.md)。BARS 目录中放已校验的 perp.npy 和 spot.npy。ARC 指 [历史研究归档](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes) 的 research/shared/direction-regimes。只需其中 index_gap/rank-market/first.npz、onset_clock/settlements.csv、premium/market/waves.csv.gz。重用缓存，五份指纹与 [data.py](data.py) 一致，未重新下载全量市场数据。

分钟数组始于 2021-12-01 UTC，前六列为开高低收、总量与主动买量。价格为整数美分。首笔从 2023-12-01 起，要求分钟有量、笔数正、首笔无异常、等于开盘且延迟小于 10 秒。entry_ms 和 exit_ms 是相对名义分钟的毫秒偏移。首笔不保证实际成交，模型未计深度和排队。资金费按实际入价时间之后、出价时间及以前的有符号费用累计。

第一版训练对首笔数组起点要求额外一格，首次执行报错并中止。修正为明确读取此前一分钟收盘，首个候选 2023-12-01 00:00 UTC 得以保留。补充了防止负索引绕到末尾的回归测试。测试窗口和门槛未变。

## 复核

- [网格](out/grid.csv) 中测试期共 210,233 个五分钟时点，59 个历史窗口有输入缺口。42,390 个合格候选经连续冷却后保留 12,135 个。每块按上下边界分组，分别拟合两目标、两方向。[训练表](out/fit.csv) 每组有效样本 2,106 至 2,383 个。16 组训练累计排除 9 个缺价时点计次（训练窗可重合，四个输出不重复计）。校准期各有 1,340 至 1,460 个时点，各留下 72 个用于定阈，不根据测试期调整。[阈值表](out/thresholds.csv)
- 三份独立程序由不同 Agent 在未看主实现和实际结果时按预案编写。[模型复算](fit-check.json) 从分钟数据重建候选、拟合与校准，核对 12,135 行的 13 列。[价格复算](price-check.json) 核对 7,808 条方法与时钟组合以及 36 组波段结果，净额误差小于 1e−12 bp。不同方法共享时点，不能按 7,808 次独立交易理解。
- 2025-10-10 23:55 UTC 的 B 与 E 共用一条被标为 suspect 的 2 分钟入价。两行均保留并计方向未中，净额均值按可定价行计算。A 两档无缺价。
- [统计复算](stats-check.json) 核对全期与末半年各 36 组、24 行自助重抽区间。无空分母。独立程序核验可重现性，不能证明来源无误或样本外有效。未做异模型盲测。
- 看到主结果后追加 [match.py](match.py)。用两种路径实现按冻结的 a 方向核对全部 24,270 条候选与延迟组合的命中、就绪和严格成功。按[分层计数](out/matched_cells.csv)做整数超几何卷积，小样本枚举验证。

## 执行

使用 Linux、Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、GNU coreutils。先准备上述公开输入，从本目录运行。目标路径须不存在。

```bash
work=$(mktemp -d)
bash replay.sh "$BARS" "$ARC" "$work/redo"
```

已从 GitHub 干净克隆 fa60c13，在相同环境重建预测、定价和独立验证。11 项专用测试通过，13 份 CSV 和 3 份 JSON 逐字节一致。不同环境的浮点尾差可能影响文件比较。另在完整提交历史的仓库根目录运行共享工作流，需 Git 与 Node 24。

```bash
python -B research/shared/v23/workflow/run.py --base fd668e62a69c0de97d92c522f234561c64afd806 --expect-head "$(git rev-parse HEAD)"
```

## 分阶段提交

- [预案 87e4d49](https://github.com/sin199/btc-v18/commit/87e4d4990336f836de05b548378a0cc0e028c6a8)
- [实现 f7ed3fe](https://github.com/sin199/btc-v18/commit/f7ed3fe55df8fc383b273ccc549e6a6eb6d44336)
- [首个参考价修正与测试 54e8e72](https://github.com/sin199/btc-v18/commit/54e8e7219183e2e6114157f0078fcbf0210e60f0)
- [锁定预测 949d13f](https://github.com/sin199/btc-v18/commit/949d13fe2c031c9417e1e0a2148d3d7d03ef9297)
- [计分实现 8e1a25c](https://github.com/sin199/btc-v18/commit/8e1a25c149214e99f1089b3aa22674e6d5835d30)
- [主结果 2ab0ecf](https://github.com/sin199/btc-v18/commit/2ab0ecf07aa9261f49db26d170ed61dcfaca271a)
- [独立复核 b729daa](https://github.com/sin199/btc-v18/commit/b729daa688f0016729ae32bfd1d5d1726220741c)
- [补充诊断约定 0918d1f](https://github.com/sin199/btc-v18/commit/0918d1fcbc64c081bfcaf8d0a4c02ac81ae16e2d)
- [同月等量对照 347d90a](https://github.com/sin199/btc-v18/commit/347d90a64a1ba8c4a6cc3b69fe82c0fe0b3dcade)
- [完整复跑 fa60c13](https://github.com/sin199/btc-v18/commit/fa60c13b67ca0a89b7d0440b8e992984ca7c436b)
