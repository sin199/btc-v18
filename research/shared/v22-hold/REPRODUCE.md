# V22 第三轮复算与交接

[研究报告](README.md) · [预案](PLAN.md) · [成交量补查](FOLLOW.md) · [旧模型补查](CHECK.md)

起点 b9cec87，预登记 4e6f18c，程序及公开分钟数据 b8c7770，原始结果 aa1e0ac，补查 6e5b722，独立后验计分与工作簿 3610a29。原信号源为 history/v15-v17 分支的 24c949d。归档权重和在线实际送达记录有区别。

## 离线复算

从仓库根目录开始。Linux 小端，Node 24，Python 3.12，安装 [固定依赖](../../requirements.txt)，保留断言。为防止加载非归档代码，历史版本从独立的干净工作树加载。取得历史提交与依赖后下列计算不需网络。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
git fetch origin history/v15-v17
o=$(mktemp -d)
git worktree add --detach "$o/legacy-src" 24c949d38e00ae6fd6a97fd3a777c15f384f30eb
(
  cd "$o/legacy-src/versions/v17/study"
  node features.cjs
  python train.py
  cmp fit/v17-bn.json ../src/v17-bn.json
  cmp fit/v17-okx.json ../src/v17-okx.json
)
cd research/shared/v22-hold
sha256sum --quiet -c INPUTS.sha256
sha256sum --quiet -c EXTRA.sha256
sha256sum --quiet -c SHA256SUMS
(cd ../v22-first && sha256sum --quiet -c INPUTS.sha256)
(cd ../v22-exits && sha256sum --quiet -c INPUTS.sha256)
node legacy.cjs "$o/legacy-src" "$o/legacy"
python study.py "$o/legacy" "$o/results"
python follow.py "$o/legacy" "$o/results" "$o/follow"
python audit.py "$o/legacy-src" "$o/results" "$o/audit"
for dir in results follow audit; do diff -qr "$dir" "$o/$dir"; done
```

可选工作簿使用 XlsxWriter 3.2.9 与 openpyxl 3.1.5。用仓库已提交的表格运行 `python book.py "$o/compare.xlsx"`，然后 `cmp V22-30-60.xlsx "$o/compare.xlsx"`。回读全部 63 行事件日和次日早间记录、7,472 行历史记录，包括辅助预警与不同模型。各模型会重复覆盖同一段行情。脚本从新目录重跑，原信号、三个输出目录和工作簿逐字节一致。不同数值库与压缩工具版本可能导致字节差异。

## 时点与来源

- 原点为 2025-12-16 00:00 UTC。i 是五分钟开盘序号。T 为原点加 (i+1)×5 分钟。V15 的提交时刻为候选收盘，V17.1 的提交时刻为下一根五分钟收盘。v17 的风险分数单独记录，按原版方向是否通过判断。V16 从归档原始空仓起点延续，只有 phase 为建立时计一次。未从趋势每根更新重复取样。
- 90 天取 79200 ≤ i < 105108，与[四版复算](../../codex-b/versions/README.md)的时点一致。逐条比对 V15、V17.1、Radar 及币安 V16。用每个真实信号截至当时的截断行情复算，确认不读取后续 K 线。对老权重的训练来源不作超出档案的保证。
- 补取 2026-12-16 00:00 至 12-19 00:00 UTC 的完整三天公开价格，原始响应的摘要和请求地址见 [sources.csv](inputs/sources.csv)。包含两所一分钟、五分钟合约价格，五分钟指数价和标记价，以及币安现货小时主动买入量。每根一分钟价格与原存档交叉检查重叠区间，聚合后高低开收与相应五分钟完全一致。归档外的时段按交易所实际 K 线计。可选联网复取命令为 `python collect.py "$o/public"`，交易所可能改版或修订数据。
- 延迟 d 分钟，基准为 T+d 的开盘价，d=0 取信号收盘。持有 h 分钟用 T+d+h 时刻已收盘的一分钟 K 线。每个 h 独立计算分母。若未到期则留空，三个时点都对、都错和窗口最高最低仅使用满 60 分钟的记录。三次都错要求三次严格反向。模拟净变化按两边不利滑点和各自名义成交价扣费，单位基点，未计资金费。不是对用户手动止盈收益的估计。
- V22 双期限使用 [上一轮特征](../v22-first/first.py)，不使用旧的首次触及标签。交易所独立，分别对两个期限做镜像逻辑回归。每折部署前 90 天末去掉 13 行，标签在部署前全部成熟，训练平价剔除。价格、主动成交量与相对价格反应只截至 T。两端的预测分数同时达到 0.55 才判多，同时不高于 0.45 才判空。输入不足或意见不一致时观望。训练样本的方向分数没有概率校准。原时钟方向底稿为 2025-12-18 至 2026-12-17 共一年，前段供训练，双期限模型从 2026-03-21 起回放 272 天。12 月 18 日与次日早间仅使用用户指定的旧版，未用未就绪的主动量替 V22 估算方向。
- 统计区间用相同的 UTC 日区块对照，保留无信号日，按抽取的总记录数加权。独立重算按毫秒索引查价并展开费用代数，核查 23,808 个价格终点（含未到期空值和多种延迟）、每个完整窗口的极值、两所 40 组回归参数的一阶最优性及输入截断。见 [checks.csv](audit/checks.csv)。历史观察重复使用，结果仅作研究依据。

## 查表

- [日内记录](results/day.csv) 的 delay=1 是主口径。dir30、dir45、dir60 为 1 正确、−1 错误、0 平价。bp 是按信号方向换算的基点，net 扣费，peak / trough 是第 30–60 分钟收盘变化的最大 / 最小值。
- [90 天及前段](results/summary.csv) 的 side 为 1 多、−1 空、0 合计。V15_label 表示原版“震荡观察”，ADX20 表示已收盘的一小时 ADX 低于 20。V19 为 W09 Clean，D1 为内部方向，D1_same 仅在 V22 发出方向时计算。checked 为所有 V15 原候选推迟至确认时刻，passed 与 rejected 拆开通过和拒绝，passed_early 用回原时刻，只用来分析延迟。
- [逐笔](results/history.csv.gz) 和 [权重](results/weights.csv) 可用于交叉核验。[补查](follow/follow.csv) 中 agree 只按 V22 两个分数相对 0.5 的同向性分组，不等同 V22 正式过线。fold1–3 是连续三个 30 天段。nonoverlap 每次发出后至少隔 13 根五分钟线。早段 V17.1 分折重训，结果文件必须通过仓库已有 SHA-256，补查逐条见 [detail.csv](audit/detail.csv)。
