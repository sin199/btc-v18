# V23 · 用全市场时钟和预期收益重新选时

**保留 V23 的原启动预警。** 用全部可用五分钟时点训练的收益模型，确实找出了旧时钟从未产生候选的行情。作为独立启动时钟，它在 OKX 与币安都丢掉了大量既有命中。带校准费用门槛的少数提醒在两所历史主段平均费后为正，样本、费用压力和新日期表现仍不足以支持实盘用途。

[冻结预案](PLAN.md) · [提醒、方向与费用](results/summary.csv) · [漏波](results/coverage.csv) · [配对区间](results/paired.csv) · [费用门槛复查](followup/concentration.csv)

## 新机制的检验

用同所已经结束的分钟和五分钟归档，以及原 A1 的量价和时钟特征。模型在所有可核对的五分钟起点拟合 T+2 开盘至 T+60 收盘的收益，训练目标保留正负方向并限制极端值。每 30 天重训，之前 275 天用最早 215 天拟合，之后 60 天单独校准。校准确定方向内分数门槛。严格费用规则另需同方向至少 30 条已到期校准提醒、扣常规费用后均值大于 2 bp，以及新条目预测毛收益达到 16 bp。

排序与费用规则都沿用每 UTC 日上限三条、间隔至少 30 分钟。原 V23 每多发一条才增加一个可用额度，额度可以跨日结转。任意历史前缀的累计发出数都不超过原规则。就算移除累计额度限制并沿用相同日上限，89 秒命中也只有 OKX 60 波、币安 68 波。 [锁定预测](predictions/calls.csv.gz) · [校准检查](predictions/calibration.csv)

## 预警覆盖和方向结果

四个历史主段，89 秒送达，扣每侧 7 bp 费滑及本所资金费后，以 T+2 开盘模拟入场、T+60 收盘退出。原方向基线使用相同成交核价和退出。每波要求提前十分钟并按方向命中，去重后计数。

| 市场、规则 | 提醒数 | 提前判对波数 | T+60 涨跌正确率 | 每笔费后 bp |
|---|---:|---:|---:|---:|
| OKX 原 V23 | 2,801 | 260 | 50.12% | −13.54 |
| OKX 收益排序 | 1,852 | 60 | 52.54% | −13.43 |
| OKX 加费用门槛 | 101 | 0 | 54.46% | +1.48 |
| 币安原 V23 | 2,903 | 278 | 51.02% | −12.47 |
| 币安收益排序 | 2,013 | 70 | 51.37% | −13.93 |
| 币安加费用门槛 | 76 | 1 | 56.58% | +3.66 |

收益排序在 OKX 找回了旧 A1 从未产生候选的 45 波，上涨 17、下跌 28，同时丢掉 258 波原命中。币安找回 55 波，上涨 25、下跌 30，丢掉 275 波原命中。每 100 条提醒提前去重命中从 OKX 9.28 降至 3.24，币安 9.58 降至 3.48。按可预警波数计，配对重抽区间为 OKX −1.44 至 −1.00 个百分点，币安 −1.47 至 −1.05 个百分点。固定旧日历只换方向时，提前命中为 OKX 237、币安 222 波，仍低于原方向。15 秒核价的结果单列，90 秒过期。 [分侧漏波和配对结果](results/coverage.csv)

## 为什么保留历史正收益记录

主结果锁定后登记追加复查。89 秒下，OKX 101 条费用门槛提醒的 95% 描述区间为 −13.78 至 +13.46 bp，币安 76 条为 −19.31 至 +25.92 bp。每侧 15 bp 压力费用下，两所平均分别为 −14.53、−12.35 bp。按这批模拟账本计算的全样本打平每侧费滑约 7.74、8.83 bp。OKX 去掉 2024 起测段后均值降至 −10.78 bp。币安 2023 起测段贡献 40/76 条，剔除后均值只余 +0.58 bp。相同每周、方向和起测段选中数量的随机期望为 −4.61、+2.46 bp，帮助衡量选择质量。

2026 两所 90 天诊断均没有符合费用门槛的提醒。最后一期参数继续回放已经归档的 12 月 16 至 22 日，两所原规则各有 21 条，收益排序各有 19 条，费用门槛仍没有通过。收益排序在 89 秒下两所均未捕捉到新波次，每笔费后 −31.22、−32.38 bp。七日数据曾用于其他策略复查，只是该收益模型的延伸诊断。 [追加预案](FOLLOWUP.md) · [逐段费用](followup/year_detail.csv) · [七日回放](followup/extension_summary.csv)

## 数据、限制与验证

使用冻结的公开 BTC 永续行情与资金费。历史包含曾用于其他 V23 研究的区间。早期 OKX 存档中一笔偏离整点的结算按实际时间计，缺标记价使用已知的最近五分钟收盘估值。模拟以开盘代理可成交价格，另列更高的费用压力。原日历的边界限制照用，不依据测试结果剔除提醒。无累计限制的诊断有一条到期路径缺失，保留在提醒分母，费用均值只用可核查记录。 [市场数据与边界](../wave/README.md)

独立重训 102 个训练块，在 870,577 个可计算五分钟时点复核分数、两次准入及累计额度。逐条复算 10,549 条提醒路径、原始波次和分层配对区间。结算、费用和遗漏波次由另一套实现计算。七日延伸和集中度复查亦已独立核对。项目可继续研究收益模型是否只适合给既有预警增加费用透明度，前提是另行事前锁定实验并积累新成交样本。 [训练复核](checks/models.csv) · [计分复核](checks/scoring.csv)

### 复算

Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、scikit-learn 1.8.0。本目录执行，各阶段读已冻结的前序产物。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
for manifest in *.sha256; do sha256sum --quiet -c "$manifest"; done
scratch=$(mktemp -d)
python freeze_payoff.py "$scratch/predictions"
python score_payoff.py "$scratch/results"
python freeze_extension.py "$scratch/extension_calls.csv.gz"
python followup_payoff.py "$scratch/followup"
python audit_payoff_fit.py "$scratch/models.csv"
python audit_payoff.py "$scratch/scoring.csv"
python audit_followup.py
for stage in predictions results followup; do diff -rq "$stage" "$scratch/$stage"; done
cmp extension_calls.csv.gz "$scratch/extension_calls.csv.gz"
cmp checks/models.csv "$scratch/models.csv"
cmp checks/scoring.csv "$scratch/scoring.csv"
```
