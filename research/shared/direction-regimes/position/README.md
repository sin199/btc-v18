# RG17 · 仓位分歧没有改善开仓方向

**在 603 条主组提醒上，3 分钟、6 分钟各少对 15 条。** 加入未平仓量、大户仓位与账户等指标后，X 相对原方向 O 改了 43 条。两档均改对 14 条、改错 29 条。把所有提醒放在统一的 3 至 6 分钟任一毫秒收取，仍然少对 9 至 19 条。保留原方向作为研究对照。

[预案](PLAN.md) · [先锁定的判断](https://github.com/sin199/btc-v18/commit/635b5a277ea98dbe9498fd2b0fc95fea3c38ad36) · [方向与成本](results/summary.csv) · [改对及改错](results/changes.csv) · [原结论](results/decision.json) · [后续组合复核](../response/README.md) · [后续送达核查](../reprice/README.md)

## 口径和结果

币安 BTCUSDT U 本位永续，T 后 60 秒判断，按 T 后 180、360 秒的首笔参考价与各自 30 分钟后同口径价格比较。主窗 2023 年 12 月至 2026 年 5 月，近期 2026 年 6 至 11 月。H 沿用整点、半点的入选提醒，P 沿用另一组时点，各自保持一小时冷却。两组共用市场，不能合计为独立样本。只比较历史开仓方向，不模拟用户的离场判断。

| 窗口和时钟 | 条数 | O → X，3 分钟 | O → X，6 分钟 |
|---|---:|---:|---:|
| 主窗 H | 603 | 344 → 329 | 354 → 339 |
| 主窗 P | 787 | 410 → 397 | 408 → 389 |
| 近期 H | 134 | 79 → 70 | 77 → 80 |
| 近期 P | 196 | 112 → 111 | 110 → 109 |

- H 主窗月均 20.1 条，X 两档准确率 54.56%、56.22%。看多 154/280、157/280，看空 175/323、182/323。43 次改向里有 35 次把原多改为空，贡献两档各 −13 条。进出每端扣 7 基点及资金费，平均净变动 −12.86、−12.74 基点。两档均满足提前条件由 73 条降至 70 条。独立波段 13,418 个，按首分钟起点，漏报 13,269、13,277 个。[波段](results/recall.csv) · [月度重抽](results/pairs.csv)
- 每个半年块的训练仅使用此前四个月，标签留出 24 小时隔离。H、P 及原多、原空分开训练。1,220 个公开日包出现 151 个缺格、395 个无效格，按 UTC 重排，缺失时退回原判断。独立复核 144 个拟合与 8,600 个方向均无差异。[来源](sources.csv) · [时间格](availability/coverage.json) · [输入与拟合](fit_check.json)
- [历史核验](market_check.json)覆盖 1,720 个时点、311,320 个接收价格路径及 20,640 行计分。[计数复核](count_check.json)覆盖 55,040 项方向和对照。另对 43 个改向涉及的 41 个 UTC 日做逐笔核验，日档共 126,929,403 笔，窗口核对 3,229,707 笔。180,001 个统一延迟在首价及主动方向取价下全部落后。这些延迟反复使用同一批提醒，不能算新样本。[逐笔复核](tick_check.json) · [统一延迟](receipt/summary.csv) · [允许各条异步的事后上界](spread/limits.csv)
- [固定权重迁移](TRANSFER.md)在 73,279 条候选上核对，未入选时点含冷却及不适用情形，仅作分钟价诊断，不能增加可发次数。[复核](transfer_check.json) · [分布变化](drift_check.json)
- 若六个方向 O、C、M、X、L、Z 一致时必须保留，只有 127 条存在分歧。即使让每一条分歧事后任选方向，两个延迟的较低正确数最多 390/603。达到两侧各 70% 和数量要求，至少要推翻 35 条一致方向。[口径](CONSENSUS.md) · [边界](consensus/bounds.csv) · [独立整数规划](consensus_check.json)。加入 E、J 后，每条分歧都知道答案时可到 482。若要求相同票型使用相同规则，另见 [RG18a](../response/README.md)。

## 接手复核

下列命令从仓库的 `research/shared/direction-regimes` 目录执行，使用项目现有 Python 环境，包含 NumPy、pandas 及支持整数规划的 SciPy。结果写入新临时目录。

```bash
out="$(mktemp -d)"
python -m position.check_results "$out/count.json"
python -m position.check_consensus "$out/consensus.json"
diff -u position/count_check.json "$out/count.json"
diff -u position/consensus_check.json "$out/consensus.json"
```

原始归档按既有脚本保留在库外。[恢复工具](restore.py)用于从公开交易包重建秒级缓存，逐日与旧摘要核对。后续环境的重复全量下载因终端连接中断，未确认完成。上述统计引用原版提交中的历史复核，未用这次不完整的恢复替代。此页只补交接，不更改原始判断、标准、结果或生产系统。
