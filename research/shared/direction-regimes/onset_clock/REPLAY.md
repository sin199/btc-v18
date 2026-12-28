# RG19 复算

仅从独立研究分支读取。复算会在临时目录写出新文件，不覆盖既有结果。检查全流程时使用 Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、scikit-learn 1.8.0。逐笔原始资料重读另需 curl 和可执行 C++17 的 g++。不需要交易所密钥或私人文件。

## 仅查公开成果

```bash
git clone --single-branch --depth=1 --branch research/onset-clock-ef64397 --filter=blob:none --sparse https://github.com/sin199/btc-v18.git btc-rg19
cd btc-rg19
git sparse-checkout set --no-cone '/research/shared/direction-regimes/*'
cd research/shared/direction-regimes
export PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=2 NUMEXPR_NUM_THREADS=1
python3 -S -m onset_clock.review
```

这个入口只用标准库，检查各批次文件摘要，从锁定方向、报价和资金费重新计算三个逐条表。Decimal 直接计算每 BTC 的 USDT 变动后换算基点。它不下载资料，也不会声称已独立验证原始交易所成交。

```bash
python3 -m unittest onset_clock.test_clocks onset_clock.test_diagnostics
python3 -m onset_clock.review full
```

完整离线模式还会从公开报价重建主结果与删减上限。独立脚本重新统计多空、逐月、交叉取价、旧 H、一致性、遗漏和区间。原方法把重抽月份转成权重，复核直接按月抽出数组并排序插值。逐笔原始 ZIP 不随仓库分发。

## 从交易所文件开始

先读 [PLAN.md](PLAN.md)、[DIAGNOSTICS.md](DIAGNOSTICS.md) 和 [RECEIPT.md](RECEIPT.md)。以下都从上面的 direction-regimes 目录执行，W 取新建的可执行目录。不要把原始资料或临时文件提交到仓库。

```bash
set -euo pipefail
W=$(mktemp -d)
python3 -m onset_clock.source "$W/months" "$W/input"
cmp "$W/input/source.json" onset_clock/months.json
cmp "$W/input/settlements.csv" onset_clock/settlements.csv
python3 -m onset_clock.audit_minute "$W/months" "$W/input" "$W/minutes.json"
python3 -m onset_clock.predict "$W/input" "$W/locked"
diff -qr onset_clock/locked "$W/locked"
python3 -m onset_clock.audit_lock "$W/input" "$W/lock.json"
python3 -m onset_clock.audit_prefix "$W/input" "$W/prefix.json"
python3 -m onset_clock.audit_similarity "$W/input/perp.npy" "$W/similarity.csv"
cmp "$W/similarity.csv" onset_clock/checks/similarity.csv
python3 -m onset_clock.audit_open bar "$W/input/perp.npy" "$W/bars.csv"
cmp "$W/bars.csv" onset_clock/checks/bar-control.csv
python3 -m onset_clock.frontier bars "$W/input" "$W/bar-limits"
python3 -m onset_clock.audit_frontier bars "$W/input/perp.npy" "$W/bar-limits" "$W/bars-audit.json"
```

只用 2021-12 至 2026-11 的月包，并用 2026-06-29 官方日包补回月包缺失的标记价。永续价格保存为美分，永续数量为 0.001 BTC，现货数量为 0.00000001 BTC，时间为 UTC 毫秒。把空缺和部分分钟当作不可用。现货原始表中的 72 条零量记录有 1 条也属于部分分钟，所以独立读取的完整零量记录数是 71。未用未来补值。每个半年抽取一个已发 K 的历史时刻，物理截断后面的行情和最后两根不应看到的现货线，再复跑整段判断。

```bash
python3 -m onset_clock.tape pin "$W/proofs" "$W/days.csv"
cmp "$W/days.csv" onset_clock/days.csv
g++ -O3 -std=c++17 -Wall -Wextra -Werror spot/prints/decode.cpp -o "$W/decode"
export RG19_WORKERS=6
python3 -u -m onset_clock.tape decode "$W/decode" "$W/days" "$W/first-tape.csv"
python3 -u -m onset_clock.tape decode "$W/decode" "$W/days" "$W/tape.csv"
python3 - "$W" <<'PYTHON'
import pandas as pd, sys
from pathlib import Path
folder = Path(sys.argv[1])
fresh, cached = [pd.read_csv(folder/f) for f in ("first-tape.csv","tape.csv")]
pd.testing.assert_frame_equal(fresh.sort_index(axis=1), cached, check_exact=True)
PYTHON
cmp "$W/tape.csv" onset_clock/tape.csv
python3 -m onset_clock.quotes "$W/days" "$W/input" "$W/tape.csv" "$W/market"
python3 -m onset_clock.audit_market "$W/days" "$W/proofs" "$W/input/perp.npy" "$W/tape.csv" "$W/market" "$W/market-audit.json"
```

第二次 decode 从本地缓存回读并再次检查每个日包的秒数组摘要。初读和回读的元数据列顺序不同，需先按列名核对 903 行 12 列所有值，再使用回读清单进入报价流程。两次没有重复下载。

这一步网络流量较大。日包在内存中逐个处理，仅保留登记窗口的秒数据。每个 ZIP 分别用 [C++](../spot/prints/decode.cpp) 和 [Python Decimal](../near/readback.py) 还原。若下载失败，可沿用已核验的 days 目录和原命令重试，输出路径须尚未生成。审核用独立 UTC 分钟集合重建跨日片段。编号跳号、整日计数差及局部分钟差分别披露。数据源修订造成校验值冲突时应保留差异，不能用变更后的市场数据冒充相同重放。

```bash
python3 -m onset_clock.grade "$W/market" "$W/results"
python3 -m onset_clock.audit_ledger "$W/market" "$W/results" "$W/ledger.json"
python3 -m onset_clock.audit_statistics "$W/results" "$W/statistics.json"
python3 -m onset_clock.audit_diagnostics "$W/results" "$W/paired.json"
python3 -m onset_clock.audit_wave "$W/input/perp.npy" "$W/results" "$W/waves.json"
python3 -m onset_clock.audit_open match "$W/input/perp.npy" "$W/results/ledger.csv.gz" "$W/per-leg.csv"
python3 -m onset_clock.frontier trades "$W/results/ledger.csv.gz" "$W/limits"
python3 -m onset_clock.audit_frontier trades "$W/market" "$W/limits" "$W/limits.json"
python3 -m onset_clock.receipt "$W/days" "$W/tape.csv" "$W/market" "$W/timing"
python3 -m onset_clock.audit_receipt "$W/days" "$W/results" "$W/timing" "$W/timing.json"
for folder in market results limits timing
do
    diff -qr "onset_clock/$folder" "$W/$folder"
done
```

`diff` 和 `cmp` 是同环境的字节比较。其他库版本、CPU、压缩库和线程设置可能影响浮点末位或 gzip 字节。先核对是否有签名、名单、时间或数值变化。重跑不能改写原始提交。

补充敏感性检查 [RANK.md](RANK.md) 从公开日包和原权重开始。38 天的 114 个压缩包合计约 1.71 GB。先前主试验解码后只存了特定秒，整日检查需要重取完整资料。下面命令接着上面的同一个 W 执行。

```bash
python3 -m onset_clock.exposure_sources "$W/extra" "$W/extra-files.csv"
cmp "$W/extra-files.csv" onset_clock/exposure-files.csv
python3 -m onset_clock.exposure_rebuild "$W/extra" "$W/input" "$W/decode" "$W/extra-files.csv" "$W/exposure"
python3 -m onset_clock.exposure "$W/input" "$W/exposure" "$W/footprint"
for f in "$W/exposure/"* "$W/footprint/"*
do
    cmp "$f" "onset_clock/exposure/$(basename "$f")"
done
python3 -m onset_clock.rank_check "$W/input" "$W/ranks"
python3 -m onset_clock.audit_path "$W/input" "$W/ranks/causes.csv"
diff -qr onset_clock/ranking "$W/ranks"
```

历史记录中，删减上限程序在第一次切换到公开逐笔计分表时读错了设为索引后的方向字段，计算中止。已[修正读取方式并加入回归测试](https://github.com/sin199/btc-v18/commit/b6881fc)。原分钟价上限复算不变，之前锁定的发出时点、模型、方向和计分脚本未修改。

## 主要字段

- [locked](locked) 包含每次训练边界、全部重估权重和候选处置。score 和 score_U 以一亿为单位表示两头的概率差，零分不发。ge 包含历史并列。reason 为 send 的新提醒加上 H 构成 selected。
- [market](market) 中每个 t 和 lag 只存一组公共报价。entry、end 以及带买卖方向的价格都是美分。时间字段以毫秒计。缺价为零。pre_sec 相对于 T，hit_sec 相对于计划送达。负一表示未触线。wait 字段只用于两档配对。
- [results](results) 中 used=1 为模拟发送，0 为被冷却拦截的观察记录。first 是常规首笔，aggressive 以主动买卖成交替代，wait 仅移动 K 入口。方向 1 为多、−1 为空。方向正确率分母包含平、缺价和零判向。均值分母只含有方向且两端价格均可用的记录。gross_bp、funding_bp、net_bp、stress_bp 分别为有符号毛变动、应付资金费、每端 7 与 15 基点情景的净变动，负资金费表示收入。group 与 used 必须一起读取。相同提醒的不同延时不能相加。
- [timing](timing) 记录全部 331 种等待，lag 相对于 T，after_decision 相对于 T+60 秒。switch 表中的 end_lag 已包括观察长度。[limits](limits) 给出事后知道结果的删减上限，分侧上限要求两侧同时过线。[checks](checks) 保存复核记录和分钟对照。

离线图表用 Matplotlib 3.10.8、Noto Sans CJK、XlsxWriter 3.2.9 和 openpyxl 3.1.5。可用 `python3 -m onset_clock.figure onset_clock "$W/overview.png"` 与 `python3 -m onset_clock.workbook onset_clock "$W/RG19.xlsx"` 重新生成。
