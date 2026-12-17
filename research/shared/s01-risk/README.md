# S01 · 复核后失效风险

[研究结论](report.md) · [固定方案](plan.md) · [输入校验](INPUTS.sha256) · [模型和结果校验](SHA256SUMS)

在共享仓库根目录运行。Linux 小端、Python 3.12 及 [固定依赖](../../requirements.txt)。使用已保存的两所候选即可离线拟合、评分。输入中 `R17x` 是主样本，`V17.1` 是旧版诊断。两个来源及两所均单独拟合。

```bash
python -m pip install -r research/requirements.txt
(cd research/shared/s01-risk && sha256sum -c SHA256SUMS)
python research/shared/s01-risk/run.py --output ../s01-replay
python research/shared/s01-risk/verify.py --output ../s01-replay
diff -rq research/shared/s01-risk/results ../s01-replay
```

若需从头重建候选，还需 Node.js 24 和固定的历史代码。下面使用尚未占用的临时路径。

```bash
git fetch origin history/v15-v17
git worktree add --detach ../s01-history 24c949d38e00ae6fd6a97fd3a777c15f384f30eb
bash ../s01-history/versions/verify.sh
python research/shared/s01-risk/build.py ../s01-history --output ../s01-scores
diff -rq research/shared/s01-risk/inputs ../s01-scores
```

[build.py](build.py) 调用 [B 第二轮](../../codex-b/versions/README.md) 的特征提取和滚动拟合函数，按标签成熟时间切分，扩展早期的样本外复核。它检查 V17.1 两张重放表的散列、实际时刻、复核价和后续触线标签，末 90 日重训分数核对 B 第二轮逐行结果。旧版权重训练截止的限制仍然存在。重建不修改冻结记录。

[inputs/bounds.csv](inputs/bounds.csv) 记录 R15x 和 R17x 每阶段最后训练标签行及首次测试行。候选 `i` 对应自 2025-12-16 UTC 零点起的五分钟开盘行，复核行 `j=i+1`，复核时刻为 `T+(j+1)×300000` 毫秒。失效线 limit 在候选时已确定。有效 valid 表示复核时仍在原方向一侧。方向分数大于零且有效才有 passed。危险分数 danger 是相对训练基准的对数赔率增量。

[risk.py](risk.py) 只在第 275 日之前已经到期的有效样本上训练校准器，训练标签数组不含测试记录。余距与波动控制变量均截至复核收盘，后续触线和方向仅作计分。[run.py](run.py) 对照原方向与三种否决策略，固定六根静默历史，记录原本可用但被否决的提醒。

## 如何复核

[verify.py](verify.py) 不调用研究模型。它从原始收盘价重建控制变量，用牛顿迭代独立估计正则逻辑回归，核对触线、评估时点、方向、逐笔匹配、资金费、成本和重采样区间。默认检查已提交结果。两次完整生成比较使用固定依赖和相同平台。换计算平台时若出现末位浮点差，可先运行该程序核对数值。

| 结果 | 口径 |
| --- | --- |
| [calibration](results/calibration.csv) · [tests](results/tests.csv) | 已成熟训练边界、训练基准率和 G 五分位。primary 只标主样本，delta 为 G 减 G+ 的 Brier 损失 |
| [loss](results/loss.csv) · [strata](results/strata.csv) | 三个数字段为起始日序，long 和 short 为多空。stratum 0 汇总全部，1 至 5 为按训练期门槛分层。空组的比例留空 |
| [candidates](results/candidates.csv.gz) | 末 90 日所有有效且原终点已到的候选。first 为复核后首次触线的根数，0 表示未触线。right 为 25 分钟方向。规则后缀 event 为匹配的严格异动终点毫秒数 |
| [decisions](results/decisions.csv.gz) · [events](results/events.csv.gz) | 60 分钟可评估网格，1 多、−1 空、0 观望。每个来源和规则分别匹配，hitT 是对应提醒时间。不能把不同方案的事件数相加 |
| [policies](results/policies.csv) · [stress](results/stress.csv) | minutes 为方向及模拟终点。touched 始终指原复核后 25 分钟内触线。net_bp 计手续费和滑点，funded_bp 另计资金费。压力测试不含资金费，异动指标只计 60 分钟 |

## 交接

最新进度以 [research/shared](https://github.com/sin199/btc-v18/tree/research/shared) 为准。S01 已完成，复算未改动原输入和原研究线。后续优先用新增数据检查延迟前后的触线差异，并与相对余距的简单基线比较。请保留本目录的冻结预案和失败记录。
