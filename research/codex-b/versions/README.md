# Codex B 第二轮 · 四版交叉复算

[研究报告](report.md) · [事先提交的预案](plan.md) · [多空汇总](results/summary.csv) · [配对检验](results/tests.csv)

## 重建

在研究分支的仓库根目录运行。Linux 小端、Node.js 24、Python 3.12、g++ 支持 C++17。引用历史分支的原始实现，避免将三套历史应用复制进研究分支。两个独立工作树分别复算原版，`run.py` 从历史树读取原始函数与复核产物，从当前仓库读取校验过的 V18 归档。以下命令使用未占用的工作树路径。

```bash
git fetch origin history/v15-v17
git worktree add --detach ../btc-history 24c949d38e00ae6fd6a97fd3a777c15f384f30eb
git worktree add --detach ../btc-v18-baseline 9c664438a891a886f4920d61b5425d5cbe3adfa7
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r research/requirements.txt
bash ../btc-history/versions/verify.sh
(cd ../btc-v18-baseline/research && python repeat.py)
(cd research/codex-b && sha256sum -c SHA256SUMS)
(cd research/codex-b/versions && sha256sum -c SHA256SUMS)
python research/codex-b/versions/run.py ../btc-history --output ../btc-replay
python research/codex-b/versions/verify.py --output ../btc-replay
diff -rq research/codex-b/versions/results ../btc-replay
```

获取源码和依赖后，回放、重训和校验均可离线完成。上游 17 张表允许末位浮点误差。历史脚本对 V16 模拟表和 V17.1 模型要求逐字节相同，本轮还校验了历史树提交号、未改动的输入、V17.1 两张重放表和 V16 模拟表的 SHA-256。复算环境使用 Node.js 24.22.3、Python 3.12.14 及 [固定依赖](../../requirements.txt)。`verify.py` 用价差独立重算事件、严格匹配、费用、方向、冷却和汇总，可单独检查已提交的结果。

## 输入和口径

- `extract.cjs` 从历史树取得 V15 的 `fv14` 和 `tape14`、V16 的 `features` 和 `run`、V17.1 的 `extract`。真实输入为各所 105,120 根 5 分钟线。回放中在分段边界、整点附近及真实信号上截断五分钟与小时行情，核对 V15、V17.1 特征与完整行情回放一致，并对 V16 四小时状态抽查前缀一致性。V16 原版另需币安每小时现货主动买卖量，OKX 仅复建 V16 的四小时趋势条件。Kronos 沿用 782 条冻结输出，分组读取原 CSV。V15 的原方向参数两所共用，来源为上游 OKX 研究，复算范围限于历史诊断。
- `signals.py` 生成全部当时可见的离散决策。`R15x` 用 252 维 V15 量价向量，方向取标准化逻辑回归分数的正负，用绝对值和校准段第 90 百分位比较，保留逆势条件，过去六根内已有合格候选就静默。它省去旧模型的延迟幅度头和事件头。`R17x` 用过去已到期的 R15x 候选重训两项 V17.1 逻辑回归，沿用 C=0.003、标准差下限 0.05、方向分数大于零和失效线条件。风险仅作标记。
- `measure.py` 用原仓 `score.py` 的事件和一对一配对。主窗口第 275 日至年末，每所 25,908 个完整 60 分钟时点，30 分钟也只用这批时点。V18 币安缺 594 个完整输入，单版记缺数，事件分母照计。组合在某一路缺数时仍可接受另一路有效信号。V15 和复核状态的比较在失效或到期当根终止。组合每次取时间上最早可发信号，重合时 V18 优先，随后跳过 6 根。
- `i` 和 `e` 为开盘行号，零点是 2025-12-16 00:00 UTC，信号收盘为 `T+(i+1)×300000` 毫秒。等待 5 分钟在 `i+2` 开盘模拟进入。固定终点以 `i+6` 或 `i+12` 收盘退出。模拟成交价按方向在进出各加不利滑点，双边费用按滑点后名义金额计，分母为未滑点入场价。各笔可重叠。资金费以开仓后、平仓时及以前的 8 小时结算档计入，币安使用费率表标记价，OKX 用结算前一根已结束的标记收盘。时间漂移在 1 秒内的结算归入整点。费率只用于事后成本。
- 资金费沿用第一轮 [补充归档](../data)。[最后一档](last-funding.csv) 取自币安 `/fapi/v1/fundingRate` 和 OKX `/api/v5/public/funding-rate-history` 的 2026-12-16 00:00 UTC 结算，覆盖恰在年末退出的一条币安 V17.1 模拟。缺失费率保留为空。V16 原版的 26 条含资金费模拟与新口径的 27 条分别保存，结算边界和标记价也有差异。

## 读表

| 文件 | 内容 |
| --- | --- |
| [summary](results/summary.csv) · [periods](results/periods.csv) | 默认 60 分钟，带 30 后缀为 30 分钟。准确率从确认收盘算，delayed_accuracy 从延迟入场算。net_bp 扣费及滑点，funded_bp 另计资金费。按事件日计 hits，按提醒日计 alert_hits |
| [stress](results/stress.csv) · [tests](results/tests.csv) | 各侧、两个到期点、三档延迟和四组单边手续费及滑点。检验为组合减 V18 的配对差值，F1 按提醒日归属命中、按事件日归属异动 |
| [decisions](results/decisions.csv.gz) · [alerts](results/alerts.csv.gz) · [events](results/events.csv.gz) | 各时点多 1、空 −1、无触发 0。v18_ready 标明是否有完整 V18 输入。只适用于币安的列在 OKX 留空。提醒和事件以毫秒时间戳互链 |
| [overlap](results/overlap.csv) · [causes](results/causes.csv) | 逐方法相对 V18 的新增、丢失、共同、早于对方和同时命中。事件漏报原因按同向匹配、已用、方向错、延迟、空间、太晚、无提醒的优先级分类。提醒误报按未配上任何事件、只有反向、已过首达、空间、延迟、重复区分 |
| [review](results/review.csv) · [kronos](results/kronos.csv) | 复核后到原到期的 25 分钟比较，invalid、rejected 是反事实。original_net 是旧版单边 10 bp、复核后立即取下一开盘的模拟。Kronos 分组保留 V15 主方向与 30 分钟终点 |
| [alignment](results/alignment.csv) · [stability](results/stability.csv) | V18 触发时的在场状态。同向、冲突、未激活分组，另列去掉合计净变动最高的单日后的均值和三个时段的均值 |
| [trend](results/trend.csv) · [trend_stats](results/trend_stats.csv) · [moves24h](results/moves24h.csv) | V16 原退出规则，开仓与退出均延迟 5 分钟。24 小时 3% 行情沿用原版，首次达标后间隔至少 24 小时，窗口内曾有同向状态且余幅至少 1% |
| [refit](results/refit.csv) · [splits](results/splits.csv) | 重训候选、复核分数、每段最后训练标签、校准和首次评估行。R17x 使用原始分数零阈值 |
| [opportunities](results/opportunities.csv) | 追加漏报诊断。从全部严格提前可行时点，依次核对评价边界、输入完整性、分数门槛、方向和冷却。每个事件一行 |

`Cut95` 将原 V18 的第 98 分位换成过去校准期第 95 分位，`NoCooldown` 保留所有达标时点，`SideCooldown` 分别对多、空冷却。三项和稳定性、门槛分解均为看到主结果后的追加诊断。原始四项检验保留。
