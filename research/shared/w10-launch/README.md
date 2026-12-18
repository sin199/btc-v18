# W10 · 启动预警复算与交接

[研究报告](report.md) · [可筛选 Excel](BTC-W10.xlsx) · [主方案](plan.md) · [补位](supplement.md) · [波动回退](hot.md)

基线 03c4c7f。冻结预案 29a409d，输入和实现 a43bafe，主结果和补位预案 6a4ad1d，核验及补位结果 7228446，回退和工作簿 f4339ad。保留共享分支并行 W07 成果。主模型和三个补充方案均未通过。未替换 V19 或 Muse，未发布新站点。

## 离线复算

在仓库根目录使用 Linux、g++、Python 3.12 和[固定依赖](../../requirements.txt)。保留断言。以下命令只读本地数据，使用新建输出目录，不会覆盖归档。为让各步能独立核验，补位和回退会各自重建旧版量价对照。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cd research/shared/w10-launch
o=$(mktemp -d)
sha256sum -c --quiet INPUTS.sha256
sha256sum -c --quiet SHA256SUMS
python run10.py --output "$o/results"
python combine.py --input "$o/results" --output "$o/supplement"
python verify10.py --main "$o/results" --supplement "$o/supplement" --output "$o/checks.csv"
python guard.py --input "$o/results" --output "$o/guard"
for part in results supplement guard; do diff -qr "$part" "$o/$part"; done
cmp checks.csv "$o/checks.csv"
```

主结果、补位和回退分别对比独立运行输出，逐文件相同。平台、压缩版本和浮点实现可能影响字节。核验程序独立重算事件、时钟、费用与配对，检查主实验 9,603 条提醒和 7,822 个事件行，补位表含重复对照的 9,635 条提醒和 4,528 个事件行。另逐时点核对 Guard 触发和盈亏。方法之间有重复，不能当作独立样本。重训两个市场共 20 个 Last 模型时擦除拟合范围后的标签并复核分数。截断未来、改动对方当根行情及本所当根主动量后再核对特征。[核验点](checks.csv)

可选复取新增行情使用 curl 和两所公开接口，若数据发生修订请保留差异。Excel 基于仓库冻结表，另需 XlsxWriter 3.2.9。同版本重复生成一致，已用 openpyxl 核对主段 515 个事件和 2,272 条分方法提醒。

```bash
python extra.py --output "$o/extra.csv"
cmp extra.csv "$o/extra.csv"
python workbook.py --output "$o/BTC-W10.xlsx"
cmp BTC-W10.xlsx "$o/BTC-W10.xlsx"
```

## 数据与读表

- [base10.py](base10.py) 使用 W09 核过的归档和 W05/W06 主动成交量。最近完整一年两所各 105,120 根基础输入。OKX 主动量缺 8 根，滚动特征会影响后续若干时点，主段 Last 完整。新增六小时的合约、指数、标记、成交和主动量见 [extra.csv](extra.csv)。时点 i 从 2025-12-16 UTC 首根开盘算起，所有发信和终点时间为对应收盘，按开盘日分折。主段 90 天、此前 180 天、末两天、追加六小时分开，各段首 12 根不记事件、末 12 根不发信，各所 78,360 个评估时点。
- [launch.py](launch.py) 分多空构造截至当前已知的结构可用性。每个候选终点按自己的历史基价核对已走过的路径，尚未发生的价格只用于到期标签。正例定位不依赖测试截尾。分类器按最高侧得分排序，真实触发量由门槛和冷却自然决定。末折 OKX Last 校准提醒数量目标为 61，实际 60，不为补齐数量修改门槛。OI 只用两所各自 182 天的 [W02 修正快照](../w02-liquidity/sources.md)，OKX 五个冲突点视为缺失，主段持仓组可用 25,188 行。公开统计实际修订时间不可完全重建。
- [逐时点决策](results/decisions.csv.gz) 列名为方案，1 多、−1 空、0 观望。持仓组在未测试段留空。ready 为主模型输入完整性，feasible 为按已知路径的方向可行性。last_up/down 为排序分，cut 为阈值。Retime 的提醒沿用 Last 时点，score 和 cut 属于时机模型。各方法详见[折内记录](results/folds.csv)和[分段结果](results/segments.csv)。分段时提醒和净值按发出行、事件和命中按终点行计算。
- [核算](evaluate10.py) 按发信收盘或等待 5 分钟的开盘至原 60 分钟收盘计算方向，平价算错。费用按成交额，1 bp 为 0.01%。主段资金费只用于事后复盘，采用 [codex-b 归档](../../codex-b/data/)，按 UTC 0、8、16 时结算，入场时刻不计、退出时刻计。结算记录缺标记价时以该边界已收盘的五分钟标记价近似。未计杠杆、叠仓、强平与市场容量。收到延迟改变提前计分，成交延迟只改变盈亏和方向。
- [补位](combine.py) 与 [波动回退](guard.py) 输出目录独立。事件表的 i 是普通配对时点，提前列另判。工作簿“提前窗口”列以提前要求归因，空白指标表示无分母或未测试。切勿用事后结果列过滤历史入场。
