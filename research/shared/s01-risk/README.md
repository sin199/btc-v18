# S01 · 复核后失效风险

[固定方案](plan.md) · [输入校验](INPUTS.sha256)

在共享仓库根目录运行。Linux 小端、Python 3.12 及 [固定依赖](../../requirements.txt)。使用已保存的两所候选即可离线拟合、评分。输入中 `R17x` 是主样本，`V17.1` 是旧版诊断。两个来源及两所均单独拟合。

```bash
python -m pip install -r research/requirements.txt
python research/shared/s01-risk/run.py --output ../s01-replay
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
