# A02 · 异动启动前的可用时间

[冻结方案 c60d849](plan.md) · [模型与时序](signals.py) · [计分与配对检验](run.py)

本研究固定同一时点的方向，检验预测未来一小时波动是否改善提醒时机。沿用原始 V18 可用样本。以首次走出 0.25% 前至少 10 分钟为主要目标。两所独立，不接在线行情。历史结果不用于直接替换推送。

按仓库固定依赖使用 Python 3.12，在仓库根目录运行。无需下载其他数据。

```bash
python -m pip install -r research/requirements.txt
(cd research && sha256sum -c CHECKSUMS)
python research/shared/a02-timing/run.py --output a02-replay
```

**[结论与下一步](report.md)** · [门槛与误差](results/folds.csv) · [新旧命中交集](results/overlap.csv) · [主检验](results/paired.csv)

接着在仓库根目录复核。原始输出目录不得已存在。跨平台浮点运算末位可能不同。

```bash
(cd research/shared/a02-timing && sha256sum -c SHA256SUMS)
diff -rq research/shared/a02-timing/results a02-replay
python research/shared/a02-timing/verify.py a02-replay
python research/shared/notice-audit/audit.py --output a02-audit
```

- 起点 97af047，方案 c60d849，模型实现 05d3c26，九份输出 1963098，伙伴复核程序 5ec1d6f。两次回放输出逐字节相同。独立检查用卷积与线性方程重算波动预测，从原始行情重建机会、方向、配对、净变动和分块区间。可用性掩码沿用 V18。历史窗口多次使用，不是独立盲测。
- 输入为两所 365 天 5 分钟行情及同一版本的冻结路径分数。每所末段有 25,908 个完整到期时点。币安受原始数据缺失影响排除 594 个，保留 25,314 个。OKX 保留 25,908 个。此处与伙伴第二轮 90 天连续测试对齐，区别于 A01 对每段测试尾部再做隔离的计数。不同段训练与校准标签仍严格隔离。
- [decisions.csv.gz](results/decisions.csv.gz) 每个有效收盘一行，i 为自 2025-12-16 UTC 零点起的开盘行号，ts_ms 为提示收盘毫秒。方向 1 多、−1 空，信号 0 为未提示。各模型的 score、cut、direction 是门槛和冷却前信息。系数按每段训练集标准化，输入为五分钟根数 3、12、48、288 的收益均方根、平均对数高低价比、平均 BTC 成交量的自然对数，另有 UTC 时间特征。
- [alerts.csv](results/alerts.csv) 按提醒计数，[events.csv](results/events.csv) 按事件计数，包含多模型对同一市场的重复统计。hit 为原始匹配，early 为首次 0.25% 前至少十分钟。before_min 为此前实际余量。possible 为满足价格条件的候选根数，usable 再要求该时点输入可用。周期分组的提醒和事件按各自开盘行号计入，跨段配对仍保留。
