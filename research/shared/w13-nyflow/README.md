# W13-NY-01 · 纽约上午主动成交背离检验

[研究报告](report.md) · [六页 Excel](BTC-W13.xlsx) · [主区间图](uncertainty.svg) · [89 次分歧拆解](inputs-findings.md) · [模型](models/absorb/model.py) · [预案](plan.md) · [结果后的诊断约定](diagnosis.md)

**历史候选未通过。** 在 research/shared 从 499df92 接手，按 [BTC Lab 最新授权](https://github.com/sin199/btc-v18/blob/b7764ffa2227a7f0be036d6259b8e1a459a870f4/AGENTS.md) 独立开发。663a611 预案，ceab9c5 模型与历史登记，560c730 主结果及补充预案，8ef29e1 核验与归因。保留 W12、V21 和其他分支原始记录。未改动 main、线上站点、部署参数、Muse 或真实账户。

## 复算

从完整仓库根目录运行。Linux、Python 3.12、系统 America/New_York 时区数据库与[固定研究依赖](../../requirements.txt)。所有输出写入新目录，保留断言。主流程仅使用本地行情。两次主回放及诊断各自逐文件相同。不同平台的浮点和压缩库可能影响文件字节。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cd research/shared/w13-nyflow
o=$(mktemp -d)
sha256sum --quiet -c INPUTS.sha256
sha256sum --quiet -c SHA256SUMS
python run13.py "$o/results"
python diagnose13.py "$o/results" "$o/diagnosis"
python verify13.py "$o/results" "$o/checks.csv"
python disagreement13.py "$o/results" "$o/attribution"
diff -qr attribution "$o/attribution"
diff -qr results "$o/results"
diff -qr diagnosis "$o/diagnosis"
cmp checks.csv "$o/checks.csv"
```

[复核图表脚本](review13.py)从归档 CSV 生成工作簿和区间图。另需 XlsxWriter 3.2.9。两次生成字节一致，已用 openpyxl 3.1.5 打开核对。

```bash
python review13.py "$o/views"
cmp BTC-W13.xlsx "$o/views/BTC-W13.xlsx"
cmp uncertainty.svg "$o/views/uncertainty.svg"
```

## BTC Lab 兼容性

[模型包](models/absorb/)只使用 Python 标准库。协议为 BTC Lab v0.2 JSONL。本所 history 需要 14 根完整五分钟线，包括连续 12 根上一时点及之前的主动买量，单位 BTC。原版 Lab 历史档的 OKX 买量为空。直接对该档运行会返回 missing。[lab13.py](lab13.py)另建历史快照，以 W09 从原始归档重建的两所主动买量补入 buy，保留源文件摘要、原始数据集 ID 和新数据集 ID，逐根核对时间及总量。币安同时核实已有 buy。主动量数组摘要按逐行小端 float64 字节算，列为 t、o、h、l、c、v、buy。没有实测接收时间，不可当作真实前瞻。

从上面同一目录继续，取研究分支固定提交的 Lab 程序。若本地没有此对象，可先运行 `git fetch origin research/btc-lab`。W12 所用的 8aadd80 和授权更新后的 b7764ff 在 Lab 评估程序上相同，[策略文件摘要](../w12-nyopen/LAB.sha256)会再次核验。

```bash
mkdir "$o/framework"
git archive b7764ffa2227a7f0be036d6259b8e1a459a870f4 research/lab | tar -x -C "$o/framework"
python lab13.py "$o/framework/research/lab" "$o/lab" --receipt lab/registration.json
diff -qr lab "$o/lab"
```

使用 [历史回执](lab/registration.json) 复验版本和散列，原样回放输出与归档一致。略去 receipt 可生成新的本地历史登记，时间、编号和相应文件散列会改变。此登记没有独立时间戳，未启动 OOS-01、常驻监控或定时作业。Lab 的 accuracy 以发信收盘为起点，对应本轮 signal_accuracy。模拟入场正确率在 Lab 逐条 delayed_right 中。

## 代码与表格口径

- [source13.py](source13.py) 以 [W12 时钟及价格](../w12-nyopen/clock12.py)、[V21 第二轮旧档](../v21-trend/data.md)及 [W09 主动量](../w09-diagnosis/flows.py) 构造输入。使用 W12 原档，未把 W12 零量敏感性版本当作已核实主动量。资金费按归档结算时间核对，缺标记价先用此前完整的标记收盘，再用旧档此前永续收盘近似。没有费率时保留未知。持仓按 W02 快照规则，币安时间戳后五分钟、OKX 四小时区间结束后五分钟可用，过期不填充。
- [signal13.py](signal13.py) 计算信号。[全部时点](results/decisions.csv.gz)为主口径按 UTC 开盘毫秒 t 给出三态。1 多、−1 空、0 观望。[观察时点](results/slots.csv.gz)中 T_ms 是收盘毫秒，cut_ms 是特征截止，i 是本所行情行号。lag_min 是量价特征相对 T 的滞后，最新价格与主动量都不能提前用。T 当根只核验收盘价格有效及有成交。跨所对照须用 T_ms，不能直接连接 i。
- [run13.py](run13.py) 逐一回放 Price、Absorb、Agree 和 Flip。[汇总](results/summary.csv) 的 side 为 0 表示合计。early 样本为 2022-01-01 至 2025-12-17 币安，recent 为 2025-12-18 至 2026-12-17，lab90 为其内 2026-09-17 至 12-15，避免重复加总。early 列为提前事件数。[提醒](results/alerts.csv.gz)及[事件](results/events.csv.gz)用 venue、period、lag_min、method 和 i 或事件索引 e 连接。事件里的 outside_or_missing 为时点不在观察窗或输入未就绪，abstain 表示在窗口内观望。priced 为可计价，funded_bp 只在结算完整时汇总，funded_known_bp 按有结果的子集计算。[压力](results/stress.csv)中的 delay 只改变成交等待。[收到延迟](results/receipt.csv)另判提前及过期。
- [pair13.py](pair13.py) 聚合[八个分层](results/strata.csv)及[主区间](results/tests.csv)。按 UTC 日做配对抽样，每日两时点同进同出。abstain_cost_bp 是被放弃的价格机会中可计价净变化之和除以全部日历天数，负值表示避开了净损失。该统计按每笔固定名义额，不是投资组合日收益率。
- [diagnose13.py](diagnose13.py) 只做事后拆分。[同一时间对照](diagnosis/paired.csv)的 bn_on_okx 表示币安发信、OKX 计价。venues 中 first_only 指只有币安，second_only 指只有 OKX。在[输入滞后](diagnosis/lag.csv)表，first_only 指只在五分钟滞后时触发，second_only 指只在十分钟时触发。
- [verify13.py](verify13.py) 用独立时钟、截断窗口、当前价格和主动量扰动、缺失注入、事件重建及费用代数式复核。改用日索引直接重抽验证全部主区间。与 BTC Lab 对照 51,840 个决策，核对成交、方向、事件和资金费。[核验记录](checks.csv)包含 626,976 个五分钟决策、6,476 个观察点、10,668 条提醒、47,748 个事件行和 1,152 组成本情景，后四项含重复对照和分段。

在主报告提交 835b708 后，按 0f87706 另做[输入拆解](inputs-findings.md)。[disagreement13.py](disagreement13.py)按绝对收盘毫秒交叉替换价格方向和本所主动量符号，并从原始聚合独立复核。
