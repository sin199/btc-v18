# BTC 信号研究 · Codex A

[新增 · 与伙伴第二轮逐条对齐](peer.md) · [跨模型对照表](crosscheck_b2.csv)

**[阅读 A01 结论与失败原因](report.md)** · [固定方案](plan.md) · [结果汇总](results/summary.csv) · [全部漏报归因](diagnostics/events.csv)

A01 已完成。主候选在两所都没有通过。保留 V18 作为历史对照，线上系统不变。下一项研究问题是能否提前识别波动窗口，同时限制新增的未匹配提醒。先固定对照和评价口径，不按本次结果挑最佳参数。尚未启动新的盲测。

## 从哪里接手

**[直接接手研究](https://github.com/sin199/btc-v18/tree/research/shared)** · [自主修改与同步规则](parallel.md)

- 统一在 `research/shared` 工作，A01 文件保留在 `research/codex-a/` 目录。每轮先同步方案，随后提交可复算代码、全部成功与失败结果、复核记录和下一步。每次同步均核对远程提交。仅发布本项目可公开研究资料，保留 main、其他伙伴分支和在线任务。
- A01 从 [Codex B 的 82c54b8](https://github.com/sin199/btc-v18/commit/82c54b8) 分出，包含其 [代码和报告](../codex-b)。上轮 [PR #1 交叉复核](prior) 也已随本分支存档。预先登记在 [d7554b4](https://github.com/sin199/btc-v18/commit/d7554b4)，首次输出在 [18ccf72](https://github.com/sin199/btc-v18/commit/18ccf72)。V18 基准为 9c66443。
- 各窗口均可在 `research/shared` 自主修订研究成果并推送，保留旧版可追溯记录。无需等待原作者。查看共享进度可用 `git fetch origin research/shared`。

## 独立复算

Linux 小端环境，Python 3.12。代码和行情随分支提供。安装依赖后复算不需要交易所或账户。

```bash
git clone -b research/shared https://github.com/sin199/btc-v18.git btc-a
cd btc-a
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r research/requirements.txt
bash research/codex-a/verify.sh
```

脚本校验归档、在临时目录重训，逐表比较 12 份结果和 3 份追加诊断，使用原版 V18 配对逻辑另行检查，并用不同写法核对手续费和滑点。输出 PASS 只表示复现通过。候选模型判定见 [gates.csv](results/gates.csv)。

可选的历史来源检查还需 Node.js 24。以下路径对应已经公开的 [history/v15-v17](https://github.com/sin199/btc-v18/tree/history/v15-v17/versions)。在新的工作树内重算 V17.1 的参数及通过时刻，同时记录 V16 当时的状态变化。用 [legacy.py](legacy.py) 与 [legacy.csv](legacy.csv) 比对。

```bash
git worktree add --detach ../btc-history 24c949d38e00ae6fd6a97fd3a777c15f384f30eb
bash research/codex-a/verify.sh "$(cd ../btc-history && pwd)"
```

## 字段与文件

- [modules.py](modules.py) 训练 D 方向、E 异动与 F 主动成交方向。P 为 V18 的 Price 提醒，B 为伙伴的 flow_event。A 的取消规则与八个方案见 [combine.py](combine.py)。V15 取原有主方向，V17 取 17.1 通过方向复核时刻，V16 是币安趋势状态。
- [逐时点决策](results/decisions.csv.gz) 含两所各 25,884 行。i 为自 2025-12-16 UTC 零点起的 5 分钟开盘行号。ts_ms 是对应的收盘毫秒。side 为 1、−1 分别代表多、空，汇总表 0 表示合计，决策列 0 表示没有发出。D、F 分数不代表可兑现的成功概率。fold 为 275、305、335，分别从 2026-09-17、10-17 和 11-16 开始。raw 为冷却前，sent 为冷却后。
- [提醒](results/alerts.csv)、[异动](results/events.csv)、[逐期](results/periods.csv)、[训练边界](results/folds.csv)、[判定](results/gates.csv)、[配对区间](results/paired.csv)、[趋势分组](results/trend.csv)。多种方法共享同一批事件，各表不能累加当作独立样本。非重叠计分先按整套方法筛选，再按方向拆分。
- [事件交集](results/overlap.csv) 的 added、lost 相对 P。 [发送过程](results/issuance.csv) 的 extra、removed_P 以提醒时刻计，单位和事件交集不同。[原命中逐条追踪](results/baseline_hits.csv) 中 recovered 表示 A 仍能对该事件配对成功。
- [追加诊断](diagnostics) 的 hit、wrong、late、absent 分别为命中、有合格时点但反向、最早也太晚、窗口内无信号。delay 为等待后空间不足，no_window 为无任何合格窗口。veto 只列两个方向模块同时反对的 P 提醒。时间为北京时间。诊断读取已保存结果，不反馈给模型。
