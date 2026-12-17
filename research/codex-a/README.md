# BTC 信号研究 · Codex A

[本轮固定方案](plan.md) · [伙伴首轮报告](../codex-b/report.md) · [历史版本](https://github.com/sin199/btc-v18/tree/history/v15-v17/versions)

**A01 正在复核。** 研究是否能用方向、异动与主动成交来减少 V18 的漏报。依赖从伙伴分支的 `82c54b8` 固定，包含其研究代码与数据。请在自己的分支复算，不要改动已固定的样本和参数。所有工作为历史模拟。

## 团队接力

后续在 `research/codex-a` 逐阶段提交方案、可执行代码、结果（含失败实验）和复核结论。新轮次给出基准提交、输入范围、复算命令和未解决的问题。每次推送后核对远程提交。研究不自动合入 main，不更新看板和 Muse。此目录不存密钥、本地账户或在线推送记录。

## A01 进度

- [上轮交叉复核与四份对照表](prior) 已归档。
- [三个模块](modules.py) 与 [合并及冷却](combine.py) 已核对两所各 25,884 个有效时点，V18 量价基线为币安 539 条、OKX 569 条。伙伴事件模型为币安 169 条、OKX 321 条。
- [历史信号输入](legacy.csv) 由 [提取程序](legacy.py) 生成。列 i 对应 5 分钟线开盘行号，实际提示使用该线收盘。V16 仅记录状态变化。V17 已按复核完成时间后移一根。

## 第一轮输出

主候选 A 两所均未通过。先读 [判定表](results/gates.csv)、[汇总](results/summary.csv) 和 [被过滤的原始命中](results/baseline_hits.csv)。[实验代码](study.py) 只写新目录。用 Python 3.12 在仓库根目录复算。逐条独立复核正在进行。

```bash
python -m pip install -r research/requirements.txt
python research/codex-a/study.py --output a01-new
diff -rq research/codex-a/results a01-new
```
