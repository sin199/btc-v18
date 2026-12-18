# W07 · 越线前分数加速的离线复算

[预案](plan.md) · [结果](report.md) · [配对检验](results/tests.csv)

W07 从共享分支的 `c14c1fb` 接手。预案提交 `3789dfa`，回放实现提交 `f988d81`。在仓库根目录使用 Python 3.12 执行以下命令。依赖见 [requirements.txt](../../requirements.txt)。验证使用 NumPy 2.3.5、pandas 2.2.3 与 scikit-learn 1.8.0。请启用断言。

```bash
set -eu
w=research/shared/w07-acceleration
out=$(mktemp -d)
(cd "$w" && sha256sum --quiet -c SHA256SUMS)
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 "$w/replay07.py" --output "$out/results"
diff -rq "$w/results" "$out/results"
```

回放完全离线，使用 W03 的路径库归档和 W06 的事件、费用与资金费核验。两次独立运行生成的 11 个文件逐字节相同。程序核对三段 Neutral 原动作及汇总、截去各段中点之后的行情时此前的动作和分数状态、真实冷却、逐事件匹配、实际成交价口径和 12 种延迟及费用组合。

- `decisions.csv.gz` 中 `i` 是从 2025-12-16 00:00 UTC 起算的五分钟开盘行。该行信息在收盘可见。记录每个就绪行的原分数、方向、补发机会与动作。各方法的 `_blocked_by` 为冷却期间最近发出提醒的行号。
- `calibration.csv.gz` 按交易所、阶段、校准段和分层记录候选数量及概率。层号等于 UTC 六小时段编号的两倍，再加高波动标记。对照仅用各层的历史触发频率。
- `alerts.csv.gz`、`events.csv.gz` 保存交易方向参照与异动配对。 `change.csv` 按事件区分新增和损失，`displaced.csv` 列出原先发出且在候选方法中被冷却挡住的提醒。
