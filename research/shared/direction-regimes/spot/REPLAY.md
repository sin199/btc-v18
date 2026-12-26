# 从 GitHub 复算 RG05 至 RG09

从新目录运行。只读 GitHub 的研究文件和币安公开归档，无需交易所密钥。不要启用 Python 的 `-O`，独立核验会使用断言。参考环境为 Linux x86-64、Python 3.12、g++ 14，另需 Bash、GNU coreutils、curl 与 Git。数值库版本见[依赖文件](../requirements.txt)。

## 先用已发布的预测和报价

```bash
git clone --single-branch --depth 1 --branch research/spot-receipt-f25ac20 --sparse https://github.com/sin199/btc-v18.git btc-sim
cd btc-sim
git sparse-checkout set research/shared/direction-regimes
git rev-parse HEAD
cd research/shared/direction-regimes
work=$(mktemp -d)
python3 -m venv "$work/env"
source "$work/env/bin/activate"
python3 -m pip install -r requirements.txt
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
bash spot/replay_all.sh "$work/evidence"
bash spot/transfer/replay.sh "$work/quarter"
```

这两步不下载行情。前者重建 RG05 的训练、测试和时间隔离检查，复算 RG06 冻结的三组模型与 11 张表，核对 RG07 判向与所有计分表、RG08 异常日界限。后者从 RG09 的已公布判断和成交参考重算判据与台账。延迟敏感性表在此模式下只验摘要，逐秒重建需要下方的两个缓存。两者都先检查本目录的所有摘要。只运行这两步不能证明交易所原始归档或逐秒构造无误。

## 从行情重新生成

缓存与结果放到仓库外。第一次运行会读取大量公开压缩档，总传输超过 30 GB，逐笔日包只保留提取的时段。建议有充足的可用磁盘和内存。可降低 `PRINT_JOBS` 和 `RG_JOBS` 限制并发。所有结果目录必须尚不存在，失败后用新的结果路径，缓存可重复使用。复用已生成的逐秒缓存时，校验摘要并重算后续步骤。若要重新下载原始档案，请从空缓存开始。

```bash
cache="$work/cache"
mkdir -p "$cache"
export PRINT_JOBS=2 RG_JOBS=2
bash spot/replay_all.sh "$work/full" "$cache/minute" "$cache/cash" "$cache/aggregate" \
  "$cache/rg06" "$cache/recheck72" "$cache/paired_days"
bash spot/transfer/replay.sh "$work/quarter_full" "$cache/minute" "$cache/rg09" "$cache/recheck09"
bash spot/delay/replay.sh "$work/receipt" "$cache/rg06" "$cache/rg09"
```

- RG06 与 RG09 **务必分开逐秒缓存**。两次都读取 BTCUSDT trades 日包，所取时段不同。跨午夜按 UTC 真实日期分片，同毫秒按交易编号排序。已锁定的摘要、数组长度或构造结果有变化都会中止。外部归档如更新，应另建版本并保留本次证据。
- RG06 使用 [score_v2.py](prints/score_v2.py) 和 [跨月修复](prints/REPAIR.md)。早期失败实现保留作记录。RG07 直接读取锁定权重，RG08 另用独立程序检查异常日及波段。RG09 使用同一权重和原先锁定的第 15/45 分钟时点。
- RG05 依赖[父研究的行情摘要](../sources.csv)与[聚合成交档案](../tape/sources.csv)。此处直接读取原先已经发布的 G 判断、训练标签和市场波段。需要从头核对原 G 时可接续[原研究说明](../REPRODUCE.md)。离线计分过程中不主动发出任何提醒。
- 每个阶段重算输出与仓库文件比较，部分浮点表按容差对照。版本不同造成浮点、归档封装或字体差异时须先定位原因，不能拿当前输出直接替换冻结结果。

## 可选的中文阅读文件

```bash
python3 -m pip install openpyxl==3.1.5 XlsxWriter==3.2.9 matplotlib==3.10.8
python3 -m spot.workbook build "$work/research.xlsx"
python3 -m spot.workbook check spot/RG05-09.xlsx
python3 -m spot.figure "$work/research.png"
```

图使用 Debian 的 Noto CJK 常规和粗体。工作簿为静态数值，无宏或外部连接。生成后逐格回读校验，并从逐条表重新计数核对首页。
