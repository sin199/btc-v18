# V21 第十轮 · 四小时后该不该重选？

[中文报告](report.md) · [对照图](comparison.png) · [166 行逐笔表](results/review.csv) · [主方案](plan.md) · [事后复盘范围](review-plan.md) · [21 项策略条件](results/criteria.csv)

未通过，维持离线研究。承接第九轮 96c55da。方案 9f9b513，行情与执行 27cd75e，统计与补充复盘范围 c01871a，结果 44fc15f，交叉验证和图 55bcca9。研究中保留共享分支并发更新。

## 从归档复算

在本目录运行。使用 Python 3.12、NumPy、pandas、GNU sha256sum。绘图另需 Matplotlib 和 Debian Noto Sans CJK。保留 Python 断言。所有输出写入新目录，默认无需联网。

```bash
set -eu
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c INPUTS.sha256
out=$(mktemp -d)
echo "$out"
export OPENBLAS_NUM_THREADS=1
python3 -B -W error -m unittest discover
python3 -B -W error replay10.py --output "$out/results"
python3 -B -W error score10.py "$out/results"
python3 -B -W error review10.py "$out/results"
python3 -B -W error audit10.py "$out/results"
python3 -B -W error check_ci10.py "$out/results"
python3 -B -W error verify10.py "$out/results"
diff -rq results "$out/results"
MPLCONFIGDIR="$out/mpl" python3 -B -W error chart10.py "$out/results" "$out/comparison.png"
cmp comparison.png "$out/comparison.png"
```

21 项单元测试通过。另有 21 项策略条件，其中 9 项未通过。程序错误会中止复核。表格、账本和图在当前环境复算后逐字节相同。字体或绘图库变化会影响图片文件。

## 数据和时钟

- 旧数据沿用[第六轮原始行情及报价约定](../v21-consensus/data.md)和[第九轮决策表](../v21-repeat/results/grid.csv.gz)，先验证依赖校验值。以交易所公开接口补齐 2026-12-16 至 18 日，两个市场各增加 864 根五分钟线与 9 次结算，向前交叉检查 12 根五分钟线和 2 次费率。币安使用报告标记价，Bybit 以结算前五分钟收盘近似。新增费率时间容差 1 秒。
- [公开请求和哈希](inputs/sources.csv)记录行情和费率列表规范 JSON 的 SHA-256，忽略接口响应时间。可选联网命令 `python3 -B -W error collect10.py "$out/refetch"` 仅下载这段固定窗口到新目录。接口将来修订时保留本次输入，另行对照。
- [新决策表](results/new_grid.csv)包括两套时钟各自完整的新增窗口及一行 context。后者为 12 月 15 日 UTC 20 时的历史衔接点，仅供连续性验证。重算沿用主期全部预热，不在 12 月 16 日重置趋势。旧期末和新增期末各最后一个 T 均不进配对。
- [排定机会](results/opportunities.csv.gz)共 14,346 行，早段、主期、延伸期各 1,736、5,429、8 个时点，每个时点分别留多空两行。t 为 UTC 毫秒，side 为 +1 多、−1 空，open 对应 T 在 UTC 08 或 16 时，midnight 对应 00 时。trend、fund、memory 后缀 0 与 4 区分 T 和 U。s000 至 s111 三位分别取趋势、资金费和历史资格的时钟。prior 和 episode 为各时钟本格方向的段内计数和段起点。source_episode 为原时钟上一格提供历史资格的段起点，缺资格记 −1。
- [旧期账本](results/ledger.csv.gz)有 4,584 行，[新增账本](results/extension.csv.gz)有 8 行，两个市场各自定价，bn 为币安，by 为 Bybit。仅对任一时钟存在目标方向趋势的机会估价。entry_i、exit_i 为相对 T 的五分钟线下标，从零开始。early、wait、late、delay、cut 依次是原进出、只推迟入场、进出都推迟、再晚五分钟进场、原入场后提前退出。cut 按开盘退出，其余到期按收盘。funded 为扣费滑并计资金费的净基点，stress_funded 采用较高成本。无量报价保留缺测，主期币安 2023-11-10 共 4 个、早段 Bybit 2020-10-10 共 1 个执行场景，均未影响主检验。未模拟盘口深度、强平或止损单成交。

## 结果索引和交叉核验

- [组合收益](results/portfolios.csv)列出总额、每个排定机会均值及每笔均值。每组 10 种情形共用可计价机会。各情形均无入选缺价，未选记零。归因是 111 对晚执行 000 的变化，增删单是 110 对晚执行 000 的变化。趋势分组及生存分组包含未筛选对照，不能作为入场依据。
- [原始账本核验](audit10.py)直接用行情重建两套趋势和费率，按历史入选集合核验状态，用独立现金流和组合权重核验价格、成本与分解。回放另与第九轮实际拥有相同交易时刻的模拟结果逐笔比对。
- [抽样区间](results/ci.csv)的 mean110 按成交笔数，vs_late、vs_early 按排定机会数。仅使用主期主时段币安空头。把同一日的差值与笔数一起抽取，整块跨期末循环，最后一块截短至日历长度。种子 2110，分位点为 1/120 和 119/120。[独立脚本](check_ci10.py)逐轮展开每天的抽样次数复核。
- [汇总核验](verify10.py)检查新增网格及执行、完整日历、240 行收益、[集中度](results/risk.csv)、[段内盈亏](results/episodes.csv)与逐笔表。中文表为主期主时段两所空单 000、110、111 的并集，钱数和净基点保留四位小数。晚执行列含对照，原名单之外的原执行列留空。原判断时间加五分钟为原入场，迟判断时间加五分钟为晚入场，分别于判断后八小时收盘退出。首次逆向时间按入场到第一根满足条件的五分钟线收盘计算。
