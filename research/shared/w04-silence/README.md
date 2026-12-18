# W04 复算与交接

[报告](report.md) · [研究预案](plan.md) · [主结果](results/) · [误报和漏报](audit/) · [后续对照预案](followup.md) · [固定时点结果](controls/) · [到期前封存](shadow/)

只做离线研究和一组独立影子记录，不修改线上逻辑。两所主检验均未通过，完整保留所有方法与观望时点。

## 从仓库根目录离线复算

Linux、Python 3.12、GNU coreutils、g++（支持 C++17 和 OpenMP）。依赖版本见 [requirements.txt](../../requirements.txt)，可用 `python -m pip install -r research/requirements.txt` 安装。请启用断言，不用 `-O`。下列命令使用已封存的数据和 W03 归档路径分，不访问交易所。重放影子预测时会在临时目录编译路径计算函数。

```bash
set -eu
w=research/shared/w04-silence
out=$(mktemp -d)
(cd "$w" && for m in SHADOW.sha256 SHA256SUMS AUDIT.sha256; do sha256sum -c "$m"; done)
python "$w/study.py" --output "$out/results"
diff -rq "$w/results" "$out/results"
python "$w/audit.py" "$out/results" --output "$out/audit"
diff -rq "$w/audit" "$out/audit"
python "$w/controls.py" "$out/results" --output "$out/controls"
diff -rq "$w/controls" "$out/controls"
python "$w/shadow.py" "$w/shadow" --output "$out/forecast.csv"
diff "$w/shadow/forecast.csv" "$out/forecast.csv"
python "$w/check_settlement.py"
```

同一环境主回放三次输出逐字节一致。归因、追加对照和封存预测各复算一致。跨平台压缩库与数值库可能有末位差异。输入核对包括 [W03](../w03-abstain/README.md)、[A03](../a03-liquidity/README.md) 和 W01 上游清单。若需从原始行情重建此前的路径计数，先按 W03 说明另存重放并比较。上游将来如有修改，可在 W04 报告提交对应的独立工作树复核。

## 决策时钟与配对

- i 是从 2025-12-16 00:00 UTC 起的五分钟开盘行号，决策收盘为 `1765843200000 + (i + 1) * 300000` 毫秒。发信 1 多、−1 空、0 观望。ready 为假时输出留空。主段为第 275–364 日，较早段第 95–274 日。第 365 日的模型用于第 366 日诊断与后续影子样本，第 365 日先预热冷却。两段历史窗口各自连续执行，彼此重新开始冷却。
- 终点 e 的一小时收盘收益同向至少 1%，前 12 根无同向达标。以 e−12 的收盘为基价，首次同向走出 0.25% 的收盘记为 first。普通命中要求 e−12 ≤ i ≤ e−2，方向一致，i < first，从 i 收盘至 e 余幅至少 0.75%，从 i+2 开盘至 e 仍至少 0.50%。按 e 从早到晚取最早未用合格提醒。十分钟命中另须 i+2 ≤ first。交易核算统一在 i+12 收盘退出，不因提前命中改变到期。
- [signals.py](signals.py) 只用本所已收盘的五分钟 OHLCV。对潜在终点 i+h，基价 i+h−12 在决策时可见。先从已知路径排除已启动或已有同向 1% 的终点，剩余数量仅表示尚未排除。模型使用 W03 价格量能特征及两侧可能终点数、离启动线余量、所需最小移动。每折前 60 日训练、后 30 日校准，各去掉最后 12 个决策行，随后 30 日冻结。校准行有各自冷却，主评估跨折延续。
- [breakout.py](breakout.py) 在所有已到期的训练突破上拟合延续和反转两个逻辑回归。评估仅取 j 与 j+1 均在可用网格的单边收盘突破，选中一根后跳过 12 根。主段与 A03 对齐。突破的时间、分母和成本独立核算。
- [audit.py](audit.py) 以原始价差重建事件与配对，复核 W03 原提醒、沉默、门槛、冷却、条件训练数、费滑与资金费、配对区间及突破账本。固定原路径分，分别扰动两所第 95 和 335 日开始的模型在测试段中部以后的价格与量，复查此前特征和重拟合预测。没有独立重写拟合器，也不能证明实时行情无延迟或事后修订。

## 查表

| 文件 | 用途 |
|---|---|
| [预测](results/predictions.csv.gz) · [校准](results/calibration.csv.gz) · [边界](results/folds.csv) | 预测行保留未就绪标记。Split 是合并流，Split_add 是其中实际新增的提醒。校准段用来固定门槛，不能计入测试 |
| [提醒](results/alerts.csv.gz) · [事件](results/events.csv.gz) · [配对变化](results/overlap.csv.gz) · [变化汇总](results/changes.csv) | 各方法重新配对。新增提醒单独计分与合并后的净增分开。误报指未普通命中，漏报以事件为分母 |
| [汇总](results/summary.csv) · [成本](results/stress.csv) · [分段](results/periods.csv) · [状态](results/regimes.csv) | 单位 bp。已知资金费另列，缺历史结算时 funded_bp 留空。按发信时刻分组的状态表不计算事件召回 |
| [概率](results/quality.csv) · [逐日](results/daily.csv) · [区间](results/tests.csv) | seg=0 为所在窗口汇总。逐日以各自开盘行所属 UTC 日统计提醒数、事件数与提前命中，按七日块配对 |
| [突破明细](results/breaks.csv.gz) · [策略](results/break_stats.csv) · [成本](results/break_costs.csv) · [状态边界](results/state_cuts.csv) · [W03 多空](results/state.csv) | Wait 观望在 per_case_bp 中计零。equal 等权三种状态，缺组留空 |
| [误报归因](audit/false.csv) · [未提前命中的原事件](audit/misses.csv) | 各阶段总误报分解。每个原未提前命中事件在每种方法下各记一次，recovered 包含普通命中升级 |
| [固定机会](controls/ledger.csv) · [规则表现](controls/fixed.csv) · [改向](controls/difference.csv) · [事后事件](controls/conditional.csv) · [方向诊断](controls/direction.csv) | 固定时点的 0 表示用两侧各半算对照期望。Foresight 与事后合格窗口只解释原因，不能参与发信 |

## 单次封存记录如何结算

[时钟](shadow/clock.json)与[预测](shadow/forecast.csv)已在 28b6565 封存。历史重放不会覆盖或重采。两所 2026-12-18 00:55 UTC 全部观望。01:55 UTC 之前运行下列结算命令返回 PENDING，不取行情、不写结果。到期后需在会话中手动执行，未设定时任务。只访问两所公开时间与 12 根已收盘的五分钟行情，依赖 curl。结算前检查快照哈希，不把观望当交易。复核时保留首次取得的结果目录。

```bash
set -eu
w=research/shared/w04-silence
out=$(mktemp -d)
python "$w/settle.py" --output "$out/settled"
if test -f "$out/settled/settled.csv"; then
  python "$w/settle.py" --replay "$out/settled" --output "$out/recheck"
  diff -rq "$out/settled" "$out/recheck"
  echo "$out/settled"
fi
```

`python "$w/check_settlement.py" --public` 可选复查前一天相同时段的两所公开 K 线，已与归档一致。离线测试用过去七日每所 2,004 个可到期时点独立核对事件与两侧提前标签。当前快照和这项历史自检均不加入主样本。

## 已结算记录离线复核

[结果](settled/settled.csv) · [取数时间](settled/retrieval.json) · [分钟核对](minute_check.csv)。在仓库根目录运行，无需联网。

```bash
set -eu
w=research/shared/w04-silence
out=$(mktemp -d)
(cd "$w" && sha256sum -c SETTLED.sha256)
python "$w/settle.py" --replay "$w/settled" --output "$out/settled"
diff -rq "$w/settled" "$out/settled"
python "$w/verify_settled.py" "$out/settled" "$w/minute_check.csv"
```

如需重新取公开分钟数据，用 `python "$w/verify_settled.py" "$w/settled" "$out/other.csv" --collect`，不要覆盖首次存档。仅在会话中执行，未设置自动任务。
