# W12-NY-01 · 纽约上午时段验证

[结论与限制](report.md) · [时段图](hours.svg) · [Excel 逐条核对](BTC-W12.xlsx) · [独立模型目录](models/nyopen/) · [时间主检验](results/timing.csv) · [多空回放](results/summary.csv)

在 research/shared 进行。起点 b344432，主预案 c769bd2，模型和 BTC Lab 历史登记 7303cce，Lab 结果及旧档复核预案 5460d37，主表和相邻时段诊断预案 e5d65e2，独立核验与图表 868b697。已保留同期 PD、V21 研究。项目主分支、线上站点和推送均未修改。

## 从哪里开始

- [预案](plan.md)和[候选模型](models/nyopen/model.py)定义信号。使用 Python 标准库及系统 America/New_York 时区。只读本所最近 13 根已收盘五分钟线，忽略另一所行情。无训练参数或训练标签。实验编号 w12-ny-01，模型 nyopen-v1，使用 [BTC Lab v0.2 的 JSONL 接口](https://github.com/sin199/btc-v18/blob/8aadd8034c405519449c8a0e7ca4d0776936b318/research/lab/README.md)。score 是过去一小时有符号变化基点。side 为 1 多、−1 空、0 观望。missing 一律观望，缺失与主动放弃分开。
- [clock12.py](clock12.py)独立向量化计算决策。五分钟开盘毫秒为 t，收盘时间 T_ms 为 t 加 300000。时刻以交易所 UTC 时间换算，纽约 09:15 对应 13:15 或 14:15 UTC。[run12.py](run12.py)负责交易与事件评估，复用 W09 事件定义。[neighbors12.py](neighbors12.py)仅生成[主结果后的诊断](neighbors.md)。
- 历史数据从 [V21 第二轮](../v21-trend/data.md)、[W11](../w11-expansion/README.md)、仓库原始二进制和 W09 尾段拼接。币安旧档与 W11 重叠的 105,120 根 OHLCV 逐一核对。W12 的零量修订另存 [revisions](revisions/) 仅作敏感性分析，适用边界见[补充预案](revision.md)。每份压缩响应先解压再按来源 SHA-256 校验。未重新抓取其他日期或覆盖原始档案。
- [verify12.py](verify12.py)用美国夏令时历法独立定位所有决策时钟，模拟数据晚到及不足，逐行核对三态、费用和事件。另以日序列重抽核对主区间，核对 BTC Lab 全部 51,840 行历史输出及原始签收文件的散列。[检查记录](checks.csv)含重复的年度修订和分段，不可当作独立样本数。

## 本地复算

从完整仓库根目录使用 Python 3.12、[固定依赖](../../requirements.txt)和系统时区数据库。保留断言，所有输出均写到新目录。主流程、核验和相邻诊断可离线运行。两次运行对应结果逐文件一致。浮点库和压缩实现不同可能影响字节。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cd research/shared/w12-nyopen
o=$(mktemp -d)
sha256sum --quiet -c INPUTS.sha256
sha256sum --quiet -c SHA256SUMS
python revision12.py
python run12.py "$o/results"
python neighbors12.py "$o/results" "$o/neighbors"
python verify12.py "$o/results" "$o/checks.csv"
diff -qr results "$o/results"
diff -qr neighbors "$o/neighbors"
cmp checks.csv "$o/checks.csv"
```

图表使用仓库中已核验的 CSV，另需 XlsxWriter 3.2.9。工作簿用 openpyxl 3.1.5 重开核对了八个工作表。

```bash
python review12.py "$o/views"
cmp hours.svg "$o/views/hours.svg"
cmp BTC-W12.xlsx "$o/views/BTC-W12.xlsx"
```

## BTC Lab 历史复算

从上面同一目录继续。使用 [8aadd80](https://github.com/sin199/btc-v18/tree/8aadd8034c405519449c8a0e7ca4d0776936b318/research/lab) 的独立评估程序，不合并该分支。若本地没有该提交，可先运行 `git fetch origin research/btc-lab`。归档数据采用实际研究仓库路径，不需另取行情。下面命令复用已登记历史回执，检查原始程序版本和模型哈希。运行结果与 [lab](lab/) 逐文件一致。

```bash
mkdir "$o/framework"
git archive 8aadd8034c405519449c8a0e7ca4d0776936b318 research/lab | tar -x -C "$o/framework"
python lab12.py "$o/framework/research/lab" "$o/lab" --receipt lab/registration.json
diff -qr lab "$o/lab"
```

不传 receipt 时按本地实际时间建立新的 historical 回执，登记编号与结果散列会变。登记记录不具备独立可信时间戳。历史接口的 asof_ms 是重建可见时间。没有启动 OOS-01，也没有计划任务。Lab 的 accuracy 为发信收盘到到期的方向得分，W12 summary 的 accuracy 以入场为准，signal_accuracy 才对应前者。Lab 只评估原始归档末 90 天，W12 另判提前量。

## 表格口径

- period 中 older 为 2022-01-01 至 2024-12-17 币安复核，earlier 和 recent 分别为随后两个 365 天。prior 和 main 为 W10 对照的 2026-03-21 至 09-16 及 09-17 至 12-15。分段和全年重叠，切勿加总。variant 为 archive 原档或 revised 修订诊断。[决策](results/decisions.csv.gz)只存不重叠时段，分段直接按日期筛选。
- [逐日](results/days.csv.gz)中 g7、g9、g11 均为事后有符号回报基点，不进入推理。日块抽样用原日历，未发信或缺失不补零，重抽后以有效分母计算。主检验看原档 earlier 与 recent 的 work 组。summer 和 winter 分别指夏令时和标准时。其他区间均供诊断。
- [提醒](results/alerts.csv.gz)用 i 表示信号行，[事件](results/events.csv.gz)用 e 表示事件终点，first 为首动行。按 venue、period、variant 及索引连接。跨版本比较用 UTC 时间。below_cost 为前一小时变动未过成本，off_clock_or_missing 为没有可用的纽约时点，opposite 为仅有反向提醒，no_window 为无可行窗口。start_in_hour 表示在工作日纽约 09:15 之后至 10:15 首动。
- 汇总 side 为 0 表示合计，逐根决策的 0 表示观望。无量入场或退出留空，priced 为可估值提醒数，sent 为所有提醒数。[成本压力](results/stress.csv)中每边按实际金额扣费。[接收延迟](results/receipt.csv)仅改变提前量和过期。[V19 交集](results/overlap.csv)为固定提醒独立配对后的对齐，未模拟合并信号。
- 只有另取最新的六个币安零量日时才需要 curl 和网络。运行 `python revision12.py --fetch "$o/fresh"` 另存新包，历史接口可能再次修订。上面的归档复算无需联网。
