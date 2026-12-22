# 复算 V23 训练标签比较

数据沿用已锁定的公开归档。本目录的代码引用同一分支下的 lead、wave、onset、skew 和 timing 等目录。[分钟和资金费来源](../wave/README.md) · [训练和检验规则](PLAN.md)

Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、scikit-learn 1.8.0。每个阶段读取已提交的前序结果，将产物写入独立目录。审计用另一套逐分钟首触计算、逐条核价和块重抽实现。模型复算用相同版本的 sklearn，复用行情加载器。常规费用和压力费用包含归档资金费。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
for manifest in *.sha256; do sha256sum --quiet -c "$manifest"; done
scratch=$(mktemp -d)
python fit_labels.py "$scratch/predictions"
python evaluate.py "$scratch/results"
mkdir "$scratch/checks"
python audit_fit_labels.py "$scratch/checks/models.csv"
python audit_metrics.py "$scratch/checks/scoring.csv"
for step in predictions results checks; do diff -rq "$step" "$scratch/$step"; done
```

预测表中的 wave、window 和 expiry 是三种训练标签对应的方向。结果表的 wave_id 是行情波次编号，符号标记实际多空。summary 的 side 指发出方向，coverage 的 side 指行情实际方向。year 为 0 的行合计四个 360 天主样本。2026 单独统计。
