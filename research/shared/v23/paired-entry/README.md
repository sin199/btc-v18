# V23 同刻多空重选结果

用同一批 V23 预警时点重选方向。新模型用前 215 天、两所各 61,620 个时点训练，只学习各侧可执行后的净值差。训练扣手续费和滑点，留后核验另扣本所资金费。[训练预案](PLAN.md) · [冻结权重](frozen.json)

| 每个机会，取消记零 | 币安 212 次 | OKX 216 次 |
|---|---:|---:|
| 原 V23 净均值 | −7.85 bp | −9.94 bp |
| 逆上一小时净均值 | −9.55 bp | −9.26 bp |
| 学习可执行净值差 | −7.69 bp | −8.43 bp |
| 相对原 V23 增益及 95% 区间 | +0.16（−4.98 至 +5.18） | +1.51（−3.95 至 +6.55） |
| 相对逆势增益及 95% 区间 | +1.87（−1.47 至 +5.11） | +0.83（−2.76 至 +4.15） |
| 原 V23 提前且有效入场并先达目标 | 36 | 31 |
| 学习可执行净值差，按同一标准计 | 25 | 26 |

**本轮未达到预先登记的前瞻复验条件。** 首波按时同向从 53 增至 67、49 增至 66。可模拟入场从 142 减至 122、151 减至 131。方向计分增加时，真正同时满足方向、入场和目标的机会反而减少。压力下净均值仍为 −16.89、−18.13 bp。

按事后两侧均可入场分组，币安新模型和原 V23 都约 −12.92 bp，OKX 新模型 −13.67 bp，仍低于简单逆势的 −13.23 bp。两侧均可入时没有得到稳定方向增益。后续评价必须继续以同一信号的提前方向、可执行入场和先达目标的交集为主要证据。

```sh
python3 -B research/shared/v23/paired-entry/fit.py --output /tmp/v23-paired-frozen.json
cmp /tmp/v23-paired-frozen.json research/shared/v23/paired-entry/frozen.json
python3 -B research/shared/v23/paired-entry/evaluate.py --output /tmp/v23-paired-results
diff -rq research/shared/v23/paired-entry/results /tmp/v23-paired-results
```

[汇总](results/summary.csv) · [配对区间](results/paired.csv) · [同刻逐笔](results/calls.csv)
