# A02 · 异动启动前的可用时间

[冻结方案 c60d849](plan.md) · [模型与时序](signals.py) · [计分与配对检验](run.py)

本研究固定同一时点的方向，检验预测未来一小时波动是否改善提醒时机。沿用原始 V18 可用样本。以首次走出 0.25% 前至少 10 分钟为主要目标。两所独立，不接在线行情。历史结果不用于直接替换推送。

按仓库固定依赖使用 Python 3.12，在仓库根目录运行。无需下载其他数据。

```bash
python -m pip install -r research/requirements.txt
(cd research && sha256sum -c CHECKSUMS)
python research/shared/a02-timing/run.py --output a02-replay
```
