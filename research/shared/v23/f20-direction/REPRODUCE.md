# 离线复核

在本目录运行。上游输入来自 2796a5f。各步读取已锁定的上游副本，另写入临时目录后比对，保留 Python 断言。复核环境 Python 3.12、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、scikit-learn 1.8.0。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
for f in *.sha256; do sha256sum --quiet -c "$f"; done
d=$(mktemp -d)
python -B clocks.py "$d/locked"
python -B predict.py "$d/frozen"
python -B nonlinear.py "$d/trees"
python -B grade.py "$d/results"
for k in locked frozen trees results; do diff -rq "$k" "$d/$k"; done
python -B audit_models.py "$d/models_checked.csv"
python -B audit_results.py "$d/outcomes_checked.csv"
diff -q models_checked.csv "$d/models_checked.csv"
diff -q outcomes_checked.csv "$d/outcomes_checked.csv"
```

可选联网复查 Binance 官方 ZIP、CHECKSUM 和各条价格。原主时段的成交按[上游步骤](../frequency20/REPRODUCE.md)核查。以下只重取本轮新增数据。

```bash
python -B index_data.py "$d/index_cache" "$d/data"
python -B audit_source.py "$d/index_cache" "$d/source_check.csv"
python -B collect_ticks.py "$d/tick_cache" "$d/ticks"
diff -rq data "$d/data"
diff -rq ticks "$d/ticks"
diff -q source_check.csv "$d/source_check.csv"
```

* [指数来源](data/sources.csv)为 2022-09 至 2026-11 月档和 2026-12-01 至 22 日日档，共 73 份、2,257,918 条。按 UTC 开盘毫秒对齐，价格按一亿倍整数保存。对每个时点取 T−65 分钟至 T−1 分钟结束的 64 根，明确排除 T 前最后一根。所需不同开盘时点 488,508 个，档内缺 3,594 个。按 64 根全齐且有效才使用的约定，7,912 个训练形态中 64 个缺输入，另排除 3 个训练平价。测试 798 个不同时点，1 个指数缺失不作改判。[独立十进制解析](source_check.csv)
* 永续量价来自[原形态](../oi-selection/PLAN.md)。训练用 2022 起测的 360 天和 2023 起测前 180 天，训练方向基于 T+2 分钟开盘与 15 根后收盘。按上破、下破分开训练，使用同一批 7,845 条。预热自 2024-03-16 至 06-13，此后 90 天只用过去完整日的排名。已有 720 天及尾段时点不重选。两种分数均受上游外部输入齐备条件限制。指数一分钟时差是假设，真实可用时间不能由归档证明。
* [模型复核](models_checked.csv)重建补充 90 天日门槛、全部特征窗口、标准化、逻辑回归一阶残差和标量反转分数。逐节点遍历冻结树后与预测核对。模型文件使用 JSON，不执行序列化代码。每日名额针对原方向。side 为原形态方向，index、hold、tree_index 等列为各自输出方向。汇总表 side 指最终方向，overlap 中 original_side 指原方向。1 为多，−1 为空，0 为合计。
* [补充成交](ticks/sources.csv)来自 59 个官方日档，独立读取 344 个端点，按编号和时间验证前后两笔，核对分钟价格范围。主段和其余时段使用 F20 的冻结端点。账本中聚合成交价格按一万倍整数，时间 UTC 毫秒。right、gross、fund、net、stress 列均以 original 方向为准。方法汇总对每条用实际输出方向重新计算，反转方向时毛幅和资金费用反号，交易成本不反号。资金费取首笔后到末笔止的本合约结算，缺标记价用相应收盘价折算。
* [独立结果检查](outcomes_checked.csv)覆盖两种延迟共 1,596 条记录，复核资金费时点、逐笔方向、改判、可定价性、分组及 96 行七日块区间。方向分层的同刻差值以被评方法的最终侧别筛选。按时间成块重抽不能校正反复研究同一历史所致的选择偏差。
