# V22 前瞻胜率独立复核

用于复核 [V22-09](https://github.com/sin199/btc-v18/pull/14) 与 [V22-10](https://github.com/sin199/btc-v18/pull/15) 的固定 Git 快照。结果包括原始记录复算、服务器回执、阶段样本覆盖和概率指标。期末按各轮冻结规则重算裁决，保留缺测和置信区间。观测继续由原研究分支运行。本工具只读取数据。

- `verify.py` 核验完整 Git 历史、锁定摘要和逐格新增记录，运行对应的冻结离线复算程序，交叉核对胜负和费用。
- `activity.py` 独立用 GitHub 活动接口提供的游标查回早期推送。冻结版 V22-09 的接口查询只读第一页，期末旧回执容易被漏掉。
- `metrics.py` 以有理数复算入出价、收益和手续费，以正负样本两两比较重算 AUC。期末使用计划里的整数随机序列，独立按研究日切取七日块重算区间。
- 阶段快照中 `final` 为 false。胜率分母是已结算预测。缺测的全错和全对范围只反映记录完整性。阶段样本不据此给未来命中率区间。Brier 0.25 和 AUC 0.5 是恒报 50% 的参照。平均预测把握与实际命中率的差值仅供描述。

## 执行

在完整历史、干净工作树上使用 Python 3.12、NumPy、SciPy、Git、curl 和 GNU sha256sum。指定原实验目录，可以用 `--expect` 固定完整提交编号。读取期间若快照移动，程序退出。可在只读检出或空目录的独立检出执行，无需再启动观测进程。阶段与期末均只查询原仓库的公开 GitHub 活动。

```sh
cd research/shared/v22-confidence
python -B -m unittest discover
python -B verify.py 09 /workspace/work/btc-live/research/shared/v22-live --page-size 17
python -B verify.py 10 /workspace/work/btc-depth/research/shared/v22-depth
```

`--offline` 只核验已有归档与账本，输出不含 GitHub 复核结果。离线分母保持原口径。遇到访问拒绝、缺少活动记录、提交不匹配或独立复算失败时，请保留原快照和报错。只有 GitHub 服务器事件能证明仓库的推送时点。已见回执和原始行情均来自既有两轮。

[复核方案](PLAN.md) · [当前快照](SNAPSHOT.md)
