# V23 等候确认与分钟入场复核

目标是在同一批原 V23 提醒和方向上留出核对时间。短窗和长窗均沿用原参考价带、结构失效、45 bp 先到目标和 T+60。以下每提醒净值含手续费、滑点和本所资金费，未入场记零。两所的近期样本高度相关。

## 看完等待柱后，多给五分钟准备

近期 2026-12-18 至 12-28 UTC。第一步 215 日训练，截至 T+5 的 23 项特征，岭回归分别拟合两所；第二步用随后 60 日已见信号的评分分位确定保留门槛。币安校准 122 条留 85 条，OKX 125 条留 87 条，简单规则保留数相同。验收日期与结果在模型冻结后才读取。

| 方式 | 币安可入 / 联合命中 / 净 bp | OKX 可入 / 联合命中 / 净 bp |
|---|---:|---:|
| 原 T+5 | 20 / 4 / −3.70 | 21 / 4 / −10.78 |
| 直接等 T+10 | 14 / 1 / −9.93 | 15 / 3 / −5.97 |
| 简单筛选再等 T+10 | 9 / 1 / −10.18 | 11 / 3 / −5.85 |
| 学习等候柱再等 T+10 | 7 / 0 / −2.56 | 10 / 2 / −3.45 |

联合命中为方向提前正确、实际模拟可入、目标先触及同时成立。学习筛选比等量随机保留少亏（随机期望 −7.28、−4.81 bp），但近期联合命中降至 0、2，费后均值仍为负。分解原本 4 个成功，直接等 T+10 时币安丢了 3 个、OKX 丢了 2 个并新增 1 个。丢失的 5 个均因开盘超出原价带。仅改确认筛选，无法找回已经错过的原价机会。

[预案](PLAN.md) · [冻结模型](frozen.json) · [双时期汇总](results/summary.csv) · [逐笔](results/calls.csv)

## 缩短为 T+6 至 T+8 的分钟窗口

同一 61 条提醒，各自补取 60 根交易所官方已收盘分钟线。现有五分钟档案和分钟线聚合逐值对上。去重后币安 1,620 根、OKX 1,660 根。用分钟线复算原 T+5 结果，近期 61 条入场净值与五分钟原对照一致。候选在 T+6、T+7、T+8 三个开盘中取第一笔仍符合原价带且未失效者，期间先触失效则取消。

| 方式 | 币安 30 条 | OKX 31 条 |
|---|---:|---:|
| 原 T+5，可入 / 联合命中 | 20 / 4 | 21 / 4 |
| T+6～T+8，可入 / 联合命中 | 24 / 3 | 23 / 4 |
| 每提醒费后净值，原到候选 | −3.70 → −7.32 bp | −10.78 → −11.66 bp |
| 加倍成本的候选净值 | −20.13 bp | −23.54 bp |

币安多了 4 次模拟入场，未新增联合命中，丢了原先 1 次。OKX 入场新增 3 次、丢失 1 次，联合命中一增一减。两所都未通过这次复验条件。分钟开盘为研究参考价，手动成交的实际价格和接收时间需另外记录。

[分钟预案](MINUTES-PLAN.md) · [分钟原始输入](minute-inputs) · [汇总](results/minute-summary.csv) · [逐笔](results/minute-calls.csv)

## 复核

```sh
cd research/shared/v23/confirm-entry
python3 -B -W error paths.py
OPENBLAS_NUM_THREADS=1 python3 -B -W error fit.py /tmp/v23-confirm-refit.json
cmp frozen.json /tmp/v23-confirm-refit.json
OPENBLAS_NUM_THREADS=1 python3 -B -W error assess.py --output /tmp/v23-confirm-eval
python3 -B -W error fetch_minutes.py minute-inputs --verify
OPENBLAS_NUM_THREADS=1 python3 -B -W error minute_assess.py --output /tmp/v23-confirm-eval
diff -rq results /tmp/v23-confirm-eval
```
