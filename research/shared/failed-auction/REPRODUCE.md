# 接手和复算

只依赖公开行情与本目录内的研究文件。不读取账户、交易权限、推送设置或未开放的前瞻资料。真实行情的源文件留在仓库外。所有时间为 UTC。报价为模拟收到后的公开成交价，不能证明真实送达、可成交量或滑点。

## 一分钟内核对核心数字

在空目录取得独立研究分支。已有工作树的伙伴也可直接进入本目录。命令不切换其他工作树。

```bash
git clone --single-branch --depth 1 --filter=blob:none --sparse \
  --branch research/failed-auction-5ec3701 https://github.com/sin199/btc-v18.git btc-receipt
cd btc-receipt
git sparse-checkout set research/shared/failed-auction
cd research/shared/failed-auction
python3 -B quick_check.py
```

[快速核对](quick_check.py)只需要 Python 3.10 或更新版本。先检查本地 SHA-256 清单，再读原始候选、分钟记录、单笔相邻成交证明和已锁定的取消清单。按严格涨跌重算四个时点的合计与多空、月均、缺测和四次均对。它只能验证仓库内文件相互一致。独立核对原始行情需要执行以下全量流程。不要用 Python 的 `-O` 选项关闭断言。

## 全量复算

使用 Linux、Python 3.12.14、GNU coreutils、diff、curl。脚本将 BLAS 线程固定为 1，模型拟合还受数值库平台影响。请用独立、可写、仓库以外的空缓存，预留数 GB 临时空间和数十 GB 的首次归档下载流量。中断后可以复用同一个缓存。若要重新下载所有归档核验，换全新的缓存路径。日历汇总写到新的目录，复跑该步请另给未使用的输出路径。不要在已有清单上覆写新的结果。

```bash
set -eu
cache=$(mktemp -d)
python3.12 -m venv "$cache/env"
. "$cache/env/bin/activate"
python -m pip install -r requirements-replay.txt
sh repeat_minutes.sh "$cache/raw"
sh repeat_ticks.sh "$cache"
sh repeat_receipt.sh "$cache"
sh repeat_clocks.sh "$cache"
python -B months.py "$cache/calendar89"
diff -rq calendar89 "$cache/calendar89"
python -B side_audit.py "$cache/side"
diff -rq side_result "$cache/side"
python -B verify_side.py
```

每个脚本先校验相应摘要，再向新临时目录写入产物，终端显示结果目录。下游读本目录锁定的上游文件，重建的上游结果须逐个与提交内容相同。缓存中的切片只包含预定分钟。若公开文件改变，须另报差异，禁止补齐或更新原清单。已下载缓存的复跑可通过比对切片哈希检查变动，无法替代对所有 ZIP 的重新取证。无网络时可以先跑快速核对。

| 阶段 | 所需数据及输出 | 交叉检查 |
|---|---|---|
| [分钟](repeat_minutes.sh) | 244 个[月包](sources.csv)，2021-11 至 2026-11，另核实 5 个[标记价日包](valuation/daily.csv)。训练、校准、冷却、配对、价格、波段 | 逐行 CSV 复读，复建 22,628 个分段候选、独立检查六个模型，核对 83,334 个观察窗与 1,664 行表格 |
| [成交](repeat_ticks.sh) | 末年 365 个[聚合日包](tick_sources.csv)及同日 365 个[单笔日包](fill_sources.csv)。每类只保留相同 40,756 分钟。另复算 FA04 | 按月 15 日复读 12 个聚合 ZIP，另用两天单笔 ZIP 按十进制精确复读。对两类切片独立重建 4,611 个五分钟窗口和各 18,342 个目标时刻 |
| [收到后判断](repeat_receipt.sh) | 两个已关闭分钟的价格、原 S 和真实单笔报价记录。重建 FA05 和全年归档覆盖 | 复核 2,667 个时点与延迟组合、逐月保留数、方向、资金费、区间和漏报 |
| [四时钟](repeat_clocks.sh) | 额外两年[487 个日包](clock_sources.csv)，仅取 S 相关日期，末年复用已有单笔切片 | 每三个月挑第一个有目标的日期，8 个原始日包用独立解析验证。另查 9,240 个起止时刻、4,620 个窗口、重复样本与同月同侧差值 |

本次在新目录复算并逐字节比对。分钟阶段 10 组、末年成交及数量对照 15 组、收到后判断 4 组、四个延迟时点 6 组均一致，月历和多空差值也一致。逐笔复算复用已校验的切片，另抽查新增日包中的 8 份 ZIP，独立解析 26,470,447 行，选中 123,743 笔均与切片吻合。研究图和 Excel 已从 GitHub 下载后与生成文件逐字节核对。

### 关键研究节点

- [FA01/02 预案](https://github.com/sin199/btc-v18/commit/df788e91) → [决策锁定](https://github.com/sin199/btc-v18/commit/c58a8fa0) → [分钟结果](https://github.com/sin199/btc-v18/commit/793f033e) → [独立复算](https://github.com/sin199/btc-v18/commit/fd3a0c74)。
- [FA03 预案](https://github.com/sin199/btc-v18/commit/353c8a80) → [冻结时点](https://github.com/sin199/btc-v18/commit/0c3f2fd8) → [聚合结果](https://github.com/sin199/btc-v18/commit/b7f3ea0e)。保留[单笔调查](RAW.md)、[编号要求](BAR-CHECK.md)、[整窗为空的断言修订](EMPTY.md)及原始脚本。实际复算用 `reconcile_full.py` 和 `check_tape_full.py`。旧版脚本留作审计。
- [FA04 已选清单](https://github.com/sin199/btc-v18/commit/4b83999c) → [分钟对照](https://github.com/sin199/btc-v18/commit/45e977dd)。单笔另有[时点锁定](https://github.com/sin199/btc-v18/commit/940515d7)、[两个延迟及少发结果](https://github.com/sin199/btc-v18/commit/3b5188ad)、[独立核对](https://github.com/sin199/btc-v18/commit/ec06aba2)。
- [FA05 预案](https://github.com/sin199/btc-v18/commit/bd35d614) → [已知一分钟后的选择](https://github.com/sin199/btc-v18/commit/051c628b) → [结果](https://github.com/sin199/btc-v18/commit/09d131f5) → [验证](https://github.com/sin199/btc-v18/commit/4848321a)。
- [FA06 预案](https://github.com/sin199/btc-v18/commit/387737cb) → [时间清单](https://github.com/sin199/btc-v18/commit/646ba12e) → [统计](https://github.com/sin199/btc-v18/commit/5ffa6cbb) → [独立核对实现](https://github.com/sin199/btc-v18/commit/65d667cb)。

### 只读结果

原始代码和数字按以下方式对应。

- `t` 表示发出候选的毫秒时间戳，`side` 为 1 看多、−1 看空、0 合计。FA01/02 的 `s` 表示原始突破方向。时刻为 T，首个新增完整分钟结束是 T+60 秒。候选出现后 5 分钟才确认，不能当作突破之前的预测。
- `stats` 和 `budget_min` 的 `delay` 单位为分钟。`tick_stats` 和 `raw_result` 使用 `delay_sec` 或 `delay_min` 列名。单笔逐条清单及 `budget_ticks` 的 `delay` 是秒。`received_result` 与 `clock_result` 的 `clock` 单位为秒。
- `n` 始终包含平价、缺价。用于核价的相邻记录应满足严格前一条 < 目标 ≤ 首条，实际时间在同一分钟、等待 ≤5 秒、编号相差 1。缺报价时 `known=0`，`right=0`，不估算收益。以美分保存价格时有 `cents` 后缀，`received.csv` 的 `reference` 和 `observed` 也用美分。数量单位为百万分之一 BTC。
- 净幅 bp = 方向 × (终价 − 起价) / 起价 × 10,000 − 方向 × 资金费 bp − 单边费率 bp × (1 + 终价 / 起价)。结算按实际核价时间左开右闭，采用最近完整分钟的标记收盘。单边 7 bp 和 15 bp 分别为普通与压力情景。没有成交深度、排队、真实交易延迟或账户费率。
- 均匀少发以同月同方向实际保留数量计算条件期望。配对差按自然月整体有放回重抽，周块从各研究窗口起点切分。区间是对重复使用历史的描述，不涵盖团队全部试验的多重筛选风险。
- `prior` 指 2023-12 至 2025-11 的 798 条，`published_year` 指 2025-12 至 2026-11 的 357 条，`full` 合计 1,155 条。它们重叠，不能重复加总。时点都来自冻结的同一清单。

### 生成离线阅读材料

图表依赖 Linux 的 Noto Sans CJK 字体。表格生成后用独立读取器逐条验证 4,620 行时间和价格。两份均为离线研究材料，不运行网络服务。

```bash
python -m pip install -r requirements-export.txt
out=$(mktemp -d)
python -B workbook.py "$out/receipt.xlsx"
python -B figure.py "$out/receipt.png"
```

复核记录包括 [月包](raw-check.json)、[候选](decisions-check.json)、[分钟价格](price-check.json)、[表格](tables-check.json)、[聚合筛选](outside-check.json)、[跨日抽样](samples-check.json)、[相邻成交](tape-check.json)、[两种类型结果](results-check.json)、[收到后规则](received-check.json)、[补充日包](clock-sources-check.json)及[四时钟](clocks-check.json)。
