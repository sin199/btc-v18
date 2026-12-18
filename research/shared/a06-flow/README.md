# A06 · 行情启动后还剩多大空间

[中文报告](report.md) · [手机图](A06.png) · [主检验](results/tests.csv) · [波动对照](volatility/summary.csv)

结果已封存。主动量增量和模拟净值均未通过。Vol 仅作为后续研究基线。全程离线，只读取同分支的历史归档。无账户、下单、联网和通知功能。

## 离线复算

在完整的 research/shared 检出目录中，使用 Python 3.12.14 和 [版本清单](../../requirements.txt)。从当前目录运行，保持断言开启。程序拒绝覆盖已有输出目录。

```bash
set -eu
python -B verify_a06.py
tmp=$(mktemp -d)
python -B replay_a06.py --output "$tmp/results"
diff -rq results "$tmp/results"
python -B diagnostics.py --output "$tmp/diagnostics"
diff -rq diagnostics "$tmp/diagnostics"
python -B vol_control.py --output "$tmp/volatility"
diff -rq volatility "$tmp/volatility"
```

第二、第三个计算程序读取封存的 results/calls.csv。因此应先确认主回放一致。本次复跑三个目录均字节一致。其他数学库、平台或版本可能存在末位差异。仅需重画图时可用 Pillow 13.0.0 和 Linux Noto Sans CJK SC 字体执行 `python -B chart_a06.py`，将重建本目录的 A06.png。

- 主方案 9eee086，代码 8395061，结果 a312578。见 [plan.md](plan.md)、[输入指纹](INPUTS.sha256)、[结果指纹](SHA256SUMS)。上游程序还会核对 [W05](../w05-absorption/README.md) 及其前置输入。资金费沿用 W03 计时。
- 分解约定 e93b9a5，程序 ee45a79，结果与简单对照约定 0938626。对照代码 50114dd，结果 71db5e7。两轮都已知主结果，不能算独立验证。
- 复核 4c01038。见 [verify_a06.py](verify_a06.py) 与 [补充指纹](AUDIT.sha256)。使用相同的上游对齐行情，另写循环核对触发、冷却、标签、净流、方向、现金流、训练边界和配对区间。每折截断到一个决策点复核特征。未独立重新向交易所下载逐笔数据。

## 样本和文件

| UTC 开盘日 | 币安，就绪 / 机会 | OKX，就绪 / 机会 |
|---|---:|---:|
| 较早 2026-03-21 至 09-16 | 1,724 / 1,724 | 1,723 / 1,723 |
| 主段 2026-09-17 至 12-15 | 1,022 / 1,022 | 1,017 / 1,017 |
| 额外 2026-12-16 至 12-17 16:00 前 | 28 / 28 | 27 / 28 |

两所各 105,600 根连续五分钟行情，始于 2025-12-16 00:00 UTC。币安主动量无缺测，OKX 有 8 根未通过对齐。最终 5,542 条启动记录中 5,541 条就绪，额外段有一条 OKX 缺测保留价格路径、动作和模拟净值为零，排除在预测质量与分解之外。额外段过短，只用于核对。名义日期以开盘计，区间末未到期的机会剔除，内部每 30 日滚动切分不截断测试标签。

- [calls.csv](results/calls.csv) 每行由 venue 和五分钟下标 i 唯一确定。d 为启动方向，+1 上涨、−1 下跌。at_ms 是启动收盘时间，decision_ms 是复核收盘时间，均为 Unix 毫秒。入场与到期分别在 at_ms 后 10 和 60 分钟。net15 和 net5 已乘 d，正值表示与启动方向一致。forward、adverse、signed 是按 d 对齐的事后空间与到期变化，单位 bp。Price / Flow / Lag 动作的 +1 为多、−1 为空、0 为观望。
- [训练时钟](results/folds.csv) 和 [分组](results/groups.csv) 用于复核分段。策略表中的 per_call 包含观望，per_taken 仅看实际模拟参与，funded_per_taken 仅看同时有资金费数据的参与记录。low、high 和 late 按全部机会平均。
- [两所共同起点](diagnostics/overlap.csv) · [波动和方向分解](diagnostics/tests.csv) · [Price 分层](diagnostics/risk.csv) · [Vol 逐条概率](volatility/predictions.csv)。Vol 的预测本身不使用任何主动量或下一根反应，评估采用与主实验一致的就绪行和时钟。
- 之后可用 venue 和 i 关联 Vol 与主表，在概率线以下按启动前已知量研究遗漏。保留未越界行作分母。记录实际接收时间，避免事后数据修订。追加实验另存目录和约定，保留原结论。
