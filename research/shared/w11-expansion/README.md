# W11 · 量价、波动和方向的分开验证

[报告](report.md) · [复核工作簿](BTC-W11.xlsx) · [预案](plan.md) · [数据修订规则](data-plan.md) · [追加诊断](supplement.md)

本轮在 research/shared 分阶段同步。ef364e7 锁定主问题，8c8c69b 记录零成交核查办法，859f4ce 归档前一年合约行情，c2c15a6 提交实现并登记初算后追加的拆解，5cc49ee 存档主结果，3804ecb 提交拆解、时刻上限及核验。最后额外核对与 V19 重建版的事件互补性。后两类检查均属探索性研究。未修改 V19、看板、Muse 或账户。

## 离线复算

在完整仓库根目录使用 Linux、Python 3.12 和[项目固定版本](../../requirements.txt)。保留断言，输出使用新目录。主流程只读本地行情。重跑时在当前固定环境验证了主表、拆解、合并、核验表逐文件一致。不同浮点库及压缩库可能影响文件字节。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cd research/shared/w11-expansion
o=$(mktemp -d)
sha256sum --quiet -c INPUTS.sha256
sha256sum --quiet -c SHA256SUMS
python run11.py "$o/results"
python attribution.py "$o/results" "$o/supplement"
python overlap.py "$o/results" "$o/overlap"
python verify11.py "$o/results" "$o/checks.csv"
for part in results supplement overlap; do diff -qr "$part" "$o/$part"; done
cmp checks.csv "$o/checks.csv"
```

[工作簿脚本](workbook.py)使用 XlsxWriter 3.2.9，从归档 CSV 生成 8 个工作表。可另行执行下列命令。两次生成字节相同，用 openpyxl 3.1.5 重开核对了所有工作表。无需 Excel 参与计算。

```bash
python workbook.py "$o/BTC-W11.xlsx"
cmp BTC-W11.xlsx "$o/BTC-W11.xlsx"
```

## 行情与数据质量

- 近期以 [W10](../w10-launch/README.md) 核过的币安 BTCUSDT、OKX BTC-USDT-SWAP 五分钟合约线为准，含最近完整一年 2025-12-18 至 2026-12-17 以及前两天上下文。主动成交按 [W09](../w09-diagnosis/README.md) 从原始归档重建，整组延后五分钟。OKX 主动量缺 8 根，受窗口影响，在 270 天中 Flow 与 Matched 比普通 Shape 少 24 个有效预测点。OI 沿用 W02 数据，币安快照后五分钟、OKX 四小时结束后五分钟可用，过期不前填。全时段没有跨所特征。
- [前一年行情](inputs/earlier.csv.gz)自 2024-12-16 至 2025-12-15，两所各 105,120 根。每行含开盘毫秒 t、开高低收 o/h/l/c、BTC 成交量 v、USDT 成交额 quote、交易所 venue。两所时间戳完整，交界日 2025-12-16 与旧归档逐根核对，不重复纳入。来源和 SHA-256 见 [sources.csv](inputs/sources.csv)。
- 币安月包通过官方校验和。对全部五分钟记录再与公开接口比，1 月 14 日两根、1 月 29 日四根与一分钟聚合及五分钟接口有出入，按两种接口相符值修订。8 月 29 日 06:20 至 06:30 UTC 三根确实零成交，保留原价并暂停发信。[原值及修订](inputs/changes.csv)全部保留。该评估段 77,748 个时点中，三个当根不可用，另有六个标签因入场或到期无成交缺失，重叠一个，主模型实际评分 77,740 个。所有发信在三个入场延迟与到期行都核实有成交。OKX 按 UTC 每天逐根校验确认标志、张数及 0.01 BTC 面值。历史修订可能与当时可见数据有差异。
- 只有重新抓取前一年数据才用网络，需要 curl。脚本只访问交易所的公开行情，不需账户。下列命令将结果写到临时目录，交易所若再次修订需保留差异。使用原始下载缓存复建三份输入文件逐字节一致。

```bash
python collect11.py --cache "$o/raw" --output "$o/inputs"
diff -qr inputs "$o/inputs"
```

## 时钟与表格

- [model11.py](model11.py)的年份索引 i 从各自起点的 12 月 16 日 00:00 UTC 首根开盘算起。T 是该根收盘。模拟等待五分钟使用 i+2 开盘，到期为 i+12 收盘。每折拟合 60 天，校准 30 天，均清除末 12 根。再预测 30 天。105,120 根的一年只有 270 天适合本方案连续评估。不同年份、交易所不共享参数。滚动拟合使用已到期行，测试时不按未来是否有报价或是否会发生事件决定发信。
- [训练记录](results/folds.csv)含每折时间边界、训练发生率和校准阈值。[逐根概率](results/predictions.csv.gz)的 pa 是绝对移动至少 50 bp 的概率，pd 是上涨概率。g 是事后变动基点，a、d 是事后移动和方向标签。平价 d 取 0.5。rv 是过去一小时均方根，q25 是此前参照窗的下四分位。t_ms 为发信收盘毫秒。逐时点概率和标签用各自年份的 i 对齐。
- [配对损失](results/paired.csv)、[逐折与每小时起点](results/breakdown.csv)、[概率分箱](results/calibration.csv)中，正 gain 表示候选比基准损失更低。主检验取 full、Shape、Vol、a、quiet。其余组均为诊断，realized50 由事后结果划分。Mean 的 A 为每折训练发生率，D 固定 0.5。[拆解](supplement/ablation.csv)与[时点上限](supplement/clocks.csv)不参与发信。swap 列按原时刻本模型减替换方向模型，hit_diff 是命中数除以发信数之差。
- [三态决策](results/decisions.csv.gz)的 +1、−1、0 为多、空、观望，空白表示该段不评估该模型。下划线前为时机模型，后为方向模型。发出后跳过六根。full 连续评估 270 天。prior 和 main 分开评估前 180 天及后 90 天，重置冷却，各自首 12 根不计事件、末 12 根不发信。tail 为近期额外两天。不同评估表不能加总。
- [事件](results/events.csv.gz)以终点 e 对齐，[提醒](results/alerts.csv.gz)以发信 i 对齐。使用 venue、year、period、method 和相应索引连接。事件中的 below_or_tie 指窗口内未越线或平手，opposite_only 为只有反向越线，cooldown 为冷却，no_window 为缺少合格时点。提醒中的 no_event 为匹配范围内没有事件，after_start 为已启动，lost_on_delay 为延迟后余幅不足，opposite_window 为方向相反，duplicate 为重复。[合并汇总](overlap/comparison.csv)和[逐事件对照](overlap/by_event.csv)仅用 2026 年独立分段，对比 W10 Clean，未做阈值选择。
- [分方向汇总](results/summary.csv)的 side 为 0 时表示合计，Clean 行引用 W10 同口径分段。[入场压力](results/stress.csv)的手续费、滑点均为单边 bp，按成交额计算。[收到延迟](results/receipt.csv)只改变提前判定和过期。只有近期 main 的 funded_bp 加入归档资金费，入场时刻不计、到期时刻计，缺标记价时用结算时已收盘标记价近似。净均值以每次原始入场名义金额为分母，未考虑容量、杠杆、重叠持仓分配或强平。
- [核验](verify11.py)对每组截断三次未来行情，同时抹去当根主动成交，检查所有已知特征。独立重算目标、抽查安静阈值，截去未来标签重拟合第 275 日的 16 组模型。逐行核对三态、事件、时间、主费用，并用另一种计算重算四组主区间。[核验记录](checks.csv)覆盖 312,120 个预测行、623,064 个决策行、30,055 条提醒和 21,730 个事件行。包括重复对照和分段，均非独立试验次数。
