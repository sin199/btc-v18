# 从 GitHub 复核送达研究

[结论](README.md) · [先定的检验](PLAN.md) · [数学上限的范围](CAPS.md) · [上一轮](../margin_swap/README.md)

## 用新目录取回本轮必需的文件

```bash
git clone --quiet --no-checkout --single-branch --depth=1 --filter=blob:none \
  --branch research/receipt-path-7873235 https://github.com/sin199/btc-v18.git btc-receipt
cd btc-receipt
S=/research/shared/direction-regimes
git sparse-checkout set --no-cone \
  "$S/receipt_path/" "$S/sources.csv" \
  "$S/margin_clock/locked/calls.csv" "$S/margin_clock/locked/training.csv" \
  "$S/margin_clock/observations/ledger.csv.gz" "$S/margin_clock/requirements.txt" \
  "$S/margin_swap/choices.csv" "$S/margin_swap/REVIEW.sha256" "$S/margin_swap/overlap.json" \
  "$S/margin_swap/results/summary.csv" "$S/margin_swap/results/coverage.csv" \
  "$S/index_gap/chronology-lock/decisions.csv" "$S/index_gap/rank-days.csv" \
  "$S/index_gap/seconds-market/paths.csv.gz" "$S/onset_clock/settlements.csv" \
  "$S/premium/market/waves.csv.gz"
git checkout --quiet
cd research/shared/direction-regimes
git rev-parse HEAD
```

记录分支头。若分支已前进，复核旧版需检出报告对应的提交。以下程序在 Linux 和 Python 3.12 运行，均从 `research/shared/direction-regimes` 启动。路径使用 UTC，不接交易账户。

### 只要看两端的多空方向

```bash
python3 -S -m receipt_path.offline
```

无需额外 Python 包或网络。程序验证摘要后，直接解析两个压缩数字文件。用前收和截至可见时刻的高低点重算是否取消，再分别查两端的首价、终价，核对两套日历、原判断与取消规则、多空分侧的条数与命中。这一步不重训、不验证网络来源，不代替逐毫秒全量复核。

### 直接取公开成交核查

```bash
python3 -S -m receipt_path.sample --public
python3 -S -m receipt_path.sample --public --d 1701459000000 --lag 234567
```

需要 curl。第一条检查主窗和近期各自的第一条 P 与第一条 J，可以和[归档样例](verify/samples.json)对照。第二条查主窗第一条 J，可从[原始日历](lock/calls.csv)选其他 d，延迟允许 120000 至 300000 的整数毫秒。每次还查两端。每个 `entry_id`、`end_id` 是该公开文件的成交编号，入口与终价的单位是美分。净变动按原 X 算，即使不追价会取消也保留。指定 `--source /path/to/days` 可从本地读原名 zip 与 .CHECKSUM，无 `--public` 时不会下载。

### 完整的压缩数据复算

```bash
lab=$(mktemp -d)
python3 -m venv "$lab/venv"
source "$lab/venv/bin/activate"
python3 -m pip install -r margin_clock/requirements.txt
bash receipt_path/replay.sh
```

需 GNU coreutils、Bash、git 和 g++ 支持 C++17。默认离线。脚本写入全新的临时目录，开始时打印路径。逐项比较事前日历、接收前撤回表、逐毫秒判定、两端与分月表、波段、区间、整数规划、交叉核验和 Excel。只在有 Noto Sans CJK 常规体和粗体时重绘图。参考环境为 Python 3.12、g++ 14.2、小端 Linux，图像、压缩文件、工作簿的逐字节一致还依赖字体、压缩库和包版本。若有差异，保留两份文件逐项核对，不覆盖参考件。

### 从交易所重建

```bash
bash receipt_path/replay.sh --examples
# Full reconstructions use a new scratch directory
bash receipt_path/replay.sh --public
```

两条为不同规模的选择。前者在离线复算之外取四个样例原文。后者另取 740 个日成交包、36 个月度分钟包和对应的官方校验文件，日档压缩合计约 18.83 GB，另有月包与样例请求。最多三天并行处理，每天解码完成即释放该原始压缩包，留下所需时间段和核验依据。网络中断、文件修订、哈希不符或摘要不一致时程序报错，不会替换为其他报价。

重试日档时可以复用同一个临时目录的解码缓存。将下面的 `run` 设为脚本开头实际打印的路径。在同一次构建内，成功的日期只核对缓存，缺失的日期重试。可追加 `--source /path/to/days` 优先读本地原名日档。另有 `--day YYYY-MM-DD` 选项可只取已锁定的单日。

```bash
python3 -m receipt_path.archive "$run/slices" "$run/raw" --jobs 3
python3 -m receipt_path.bundle "$run/raw" "$run/rebuilt"
diff -rq receipt_path/market "$run/rebuilt"
python3 -m receipt_path.audit_source "$run/raw" "$run/source-check.json"
python3 -m receipt_path.monthly "$run/raw" "$run/months" "$run/monthly-check.json"
cmp receipt_path/verify/source.json "$run/source-check.json"
cmp receipt_path/verify/monthly.json "$run/monthly-check.json"
```

## 接手时应注意

- 原始 X 和 B 及 P、J 筛选已由[上游](../margin_clock/REPLAY.md)生成。本轮锁定上游版本，重建日历、对齐候选来源并核对六个训练截止。重新获取 Bitfinex 历史和重训须另按上游说明使用完整稀疏检出。本轮没有重新拟合或开启新留出期。
- `before.npz` 仅有决策前收和接收阶段高低点变化。`after.npz` 为首价和终价查询所需的逐毫秒首笔及 2,100 个逐秒高低。两端同一毫秒仅取成交编号最小的一笔。价格以美分存储，时间为 UTC 毫秒，后缀为秒的字段另标。
- `sweep/common.npz` 从外到内是时间窗、日历、原方向或不追价、方向、发出或命中、延迟减 120000。维度名和次序见同一压缩包。整秒复查在 `sweep/seconds.npz`。每个毫秒都是同一批提醒的重复压力测试。
- `limits/` 中的分组允许看到未来，不能输入任何预测器。若扩展研究，开新目录记录预案和来源。保护原日历、失败结论、原始摘要和未开放封存。
