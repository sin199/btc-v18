# V23 提前方向与入场的联合训练

[冻结预案](PLAN.md) · [逐笔](results/calls.csv) · [双所汇总](results/summary.csv) · [换选时与选边](results/attribution.csv)

把“第一侧按时出现 35 bp、等待后仍能进、先达 45 bp 目标”作为一个三分类标签，固定原模型的特征和每日提醒上限。仅用前 215 天训练。随后 60 日按原版提醒数校准门槛，币安新旧各 122，OKX 新 124、旧 125。训练权重 `c24681c` 在验收前已同步。结论以本轮未用于拟合校准的最近 11 天为主。

| 回放分段 | 市场 | 原 V23 联合命中 | 联合模型 | 原 V23 费后每提醒 | 联合模型费后每提醒 |
|---|---|---:|---:|---:|---:|
| 旧 90 天 | 币安 | 36/212 | 41/221 | −7.85 bp | −5.30 bp |
| 旧 90 天 | OKX | 31/216 | 39/208 | −9.94 bp | −9.48 bp |
| 12-18 至 12-28 | 币安 | 4/30 | 4/31 | −3.70 bp | −19.86 bp |
| 12-18 至 12-28 | OKX | 4/31 | 4/30 | −10.78 bp | −14.12 bp |

新时段上，简易逆势在与联合模型完全相同的时点分别命中 5/31、5/30，净值为 −12.68、−13.68 bp。新模型没有通过预定复验条件。本次新增日期中的部分行情在其他 V23 试验见过，此处仍是事后回放。OKX 资金费采用实际结算率及同所紧邻结算的标记收盘价估算。

[事后交叉归因](DIAGNOSTIC.md)把两套提醒时点和方向交换。旧 90 天只在旧时点换新方向，联合命中从币安 36 到 35、OKX 31 到 31。换成新时点后使用旧方向，联合命中已是 40、41。旧窗口的增量主要伴随选时变化。新增日期四种组合的联合命中均为 4，币安只换到新时点的净值降至 −19.86 bp。对固定时点事后任选正确方向，币安新时点最多能命中 10、旧时点最多 6，所以新时点并非全无机会，实际选中的方向和路径仍需改进。

```sh
cd research/shared/v23/joint-target
python3 -B -W error fetch.py inputs --verify
python3 -B fit.py /tmp/v23-joint-refit
diff -rq frozen /tmp/v23-joint-refit
python3 -B evaluate.py --output /tmp/v23-joint-results
python3 -B diagnose.py --out /tmp/v23-joint-results/attribution.csv
diff -rq results /tmp/v23-joint-results
```
