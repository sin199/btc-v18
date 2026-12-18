# A04 · 概率与成本复算

**[研究结论](report.md)** · [主方案 9f531f4](plan.md) · [补充方案 305f481](followup.md) · [2,398 条记录](results/calls.csv)

只读本项目封存的两所五分钟永续行情、W03 已发模拟提醒和 A03 原模型对照。无需行情接口、文本模型、账户或通知服务。输入检查包含已发表的 W03 分数，并未在本目录重训 W03。需要从行情重建底层分数时，依次参考 [W03](../w03-abstain/README.md) 和 [A03](../a03-liquidity/README.md)。

## 复算

在共享分支根目录用 Python 3.12，保留断言。原输出保留不覆盖。对照程序读取本目录中已经封存的上一步记录，先比对主结果再运行补充复核。

```bash
set -eu
python -m pip install -r research/requirements.txt
cd research/shared/a04-calibration
for list in INPUTS.sha256 SHA256SUMS CONTROLS.sha256 AUDIT.sha256
do
    sha256sum --quiet -c "$list"
done
out=$(mktemp -d)
python -B -m unittest test_rules
python -B study.py --output "$out/results"
diff -rq results "$out/results"
python -B controls.py --output "$out/controls"
diff -rq controls "$out/controls"
python -B verify.py
```

本次环境两次重放均逐字节相同。其他版本数学库可能有浮点末位差异。五项规则测试覆盖未来改写、隔离边界、低样本回退、混入其他市场或非测试行、费用与保本分解。独立核对覆盖币安 1,185 条与 OKX 1,213 条评估记录。源码不含实盘和自动切换功能。

## 文件与时间约定

- [calibration.py](calibration.py) 只从同所历史发出的已到期样本学习偏差，校准目标分别为 event 与 profit。原分 p、调整值 q、截距 b、参考频率 base、历史分位 cut 和高分标记 high 按后缀区分。raw 里还含事后标签，实用代码必须按可见时间裁剪。修正系数固定为 10，不在末段拟合最佳参数。
- [study.py](study.py) 合并 W03 原时点、真实配对与归档。开盘行 i 从 2025-12-16 UTC 零点起数。第 i 根收盘毫秒为 t，entry_ms 为延迟五分钟后的开盘，exit_ms 为原收盘后一小时。last_label 为参与校准的最晚结果行，严格小于 i。s 为原方向，1 多、−1 空。e、first、minutes_before 分别为配对事件终点行、首次走出 0.25% 行和提前分钟，未配对留空。
- [economics.py](economics.py) 以入场前不含滑点的单位名义价值为分母计算单条 bp。费用按双边实际模拟成交名义金额计，主列不含资金费。funded_bp 沿用 W03 资金费口径，已知数见 funded_n。complete60 用全部原提醒，common 剔除无法在窗口中到达四小时终点的提醒。同一时点的总是多和总是空都每次模拟往返，随机方向取两者期望。趋势为过去一小时涨跌方向，平价观望。
- [controls.py](controls.py) 用 W03 的 VolTree 分数执行同样校准。high_tree 和 high_event 各用自己的原分历史分位。agreement 及 nonoverlap 只在 main 评估。最长串按扣费后净值非正计。各对照都是研究诊断。
- [verify.py](verify.py) 用原始 K 线重建异动与盈亏，反推校准截距核对方程，用日累计差复核配对区间，按不同公式验算费用，并从原始模型提醒交叉检查一致标签。标签命中归因沿用 W03 已封存的一对一关系，未重新下单或重配。

## 结果索引

[分数质量](results/quality.csv) · [分桶实测](results/bins.csv) · [各段](results/segments.csv) · [主检验](results/tests.csv) · [提醒和异动数](results/coverage.csv) · [高分与漏报](results/groups.csv) · [期限](results/horizons.csv) · [对照](results/baselines.csv) · [独立性检查](results/overlap.csv) · [波动对照](controls/comparison.csv) · [一致性](controls/agreement.csv) · [连亏敏感性](controls/streaks.csv)
