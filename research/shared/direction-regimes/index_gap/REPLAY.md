# 复算 RG22

[结论](README.md) · [逐条工作簿](RG22.xlsx) · [主预案](PLAN.md) · [送达与方向](INTRASECOND.md)

## 快速核对

在一个新的 Linux 目录执行，记录打印的提交号。以下命令都从该次检出的 direction-regimes 运行。只需 Python 标准库即可检查各阶段文件和两份前序清单的哈希，从旧成交参考和已锁方向重算主要分母、半小时、首触、提前与成本，再从已公开的毫秒界限和疑难样本中重算事后最多可对的数量。这里没有重新下载市场档案。

```bash
set -euo pipefail
git clone --single-branch --depth=1 --filter=blob:none --sparse --branch research/index-gap-9834fb2 https://github.com/sin199/btc-v18.git btc-rg22
cd btc-rg22
git sparse-checkout set --no-cone '/research/shared/direction-regimes/*'
cd research/shared/direction-regimes
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=2 NUMEXPR_NUM_THREADS=1
git rev-parse HEAD
python3 -S -m index_gap.review
python3 -S -m index_gap.chronology_quick
```

chronology_quick 不依赖第三方包，直接从已冻结的 183,019 个候选逐条回放 P 和 Q，独立计冷却，从首笔表核对主窗和近期多空及合计的 12 组答对数与分母。它不重训，也不复算成本、置信区间或主动成交。详细核验见后面的离线正序段。

### 可选的单日逐笔查证

从币安复取 2023 年 12 月 1 日公开校验文件和 27,120,261 字节的日包。按时间取当天第一组同日内前后都有对照的原触发，不按结果挑选。核对三个时点、两档延迟的入口和终点共 12 笔首价与毫秒时间。若已有当天 ZIP，可将 --public-day 换成 --zip 后接该文件路径。后者仅与仓库中的已锁哈希比较。

```bash
export D="$(mktemp -d)"
python3 -S -m index_gap.chronology_quick --public-day --json "$D/day.json"
cmp "$D/day.json" index_gap/chronology-public.json
```

[抽查结果](chronology-public.json)中 first_cents 从左到右为快入口、慢入口、快终点、慢终点的百分之一 USDT 整数。right 按快、慢排列。此例用于查验时序和取价，不能代表总体表现。

### 可选的轻量公开行情查证

这一步只需 Python 标准库及 curl。下载最近半年的 6 份币安分钟 ZIP 和 1 份用于确定先后顺序的逐笔 ZIP，合计 33,911,237 字节，分别对照官方校验文件及固定摘要。针对已锁 U 的 250 个近期时点，检查 8,500 根分钟和唯一一个同分钟双触时点的两个延迟。这个捷径用于核对 77 条的必要上限，不承担完整逐秒复查或训练。

```bash
export W="$(mktemp -d)"
python3 -S -m index_gap.recent --out "$W/recent.json"
cmp "$W/recent.json" index_gap/recent.json
```

## 离线复算

以下用 CPython 3.12.14，务必保留断言。若跳过轻量查证，本节会自行建立 W。后续均沿用同一个临时目录和虚拟环境。W 所在磁盘需要允许运行程序。时间转换使用系统 IANA 时区库。

```bash
if [ -z "${W:-}" ]; then export W="$(mktemp -d)"; fi
python3 -m venv "$W/venv"
source "$W/venv/bin/activate"
python3 -m pip install numpy==2.3.5 pandas==2.2.3 scipy==1.17.0 scikit-learn==1.8.0 \
  XlsxWriter==3.2.9 openpyxl==3.1.5 matplotlib==3.10.8 fonttools==4.69.1
python3 -m unittest discover -s index_gap -t .
python3 -m index_gap.review full
python3 -m index_gap.review book
```

full 以已发布的输入和权重重新计算评分、重抽样、波段漏报、选时排名、可行性及逐秒汇总，共核对 37 个输出。book 读取 15 个工作表，核对 254,101 个数据单元格、列名、行数、顺序及外链。以上均不要求重新拟合或连接交易所。

### 只离线复核排名、配对和资料敏感性

本段可紧接虚拟环境安装步骤执行。离线版本从压缩首笔表还原每个日摘要、重算早期未选对照、两档分组及区间。分钟对账使用已登记的相异分钟，基线方向来自已固定的表。要直接和全部原始分钟、逐笔日包逐一核对，见全量重建段。

```bash
export J="$(mktemp -d)"
python3 -m index_gap.audit_rank_lock "$J/rank-lock-check.json"
python3 -m index_gap.audit_rank_market "$J/rank-grid-check.json"
python3 -m index_gap.rank_grade "$J/rank-results"
diff -qr "$J/rank-results" index_gap/rank-results
python3 -m index_gap.audit_rank_grade "$J/rank-score-check.json"
python3 -m index_gap.audit_quotes "$J/quote-check.json"
for f in rank-lock-check rank-grid-check rank-score-check quote-check; do cmp "$J/$f.json" "index_gap/$f.json"; done
python3 - <<'PY'
from index_gap.rank_book import tables, verify_workbook
from pathlib import Path
import json
root=Path("index_gap")
audit=verify_workbook(root/"RG22-rank.xlsx",tables(root))
assert audit==json.loads((root/"rank-book-check.json").read_text())
print(audit)
PY
```

### 只离线复核时间正序对照

本节和排名复核可以分别运行。这里从锁定输入开始，还原全体 P、Q、冷却后的名单、缺少对应触发的记录、跨块历史、各项费用、漏报和[同一时点的三方对照](chronology-context/common.csv)。核验 17 个文件，另逐格检查正序工作簿。Q 触发只依赖当时及以前的输入。followup.csv 和 anchors.csv.gz 都在名单已定后才制作，含较晚的配对去向，禁止用作当时的特征。

```bash
export I="$(mktemp -d)"
python3 -m index_gap.chronology_lock "$I/chronology-lock"
diff -qr "$I/chronology-lock" index_gap/chronology-lock
python3 -m index_gap.audit_chronology_lock "$I/chronology-lock-check.json"
cmp "$I/chronology-lock-check.json" index_gap/chronology-lock-check.json
python3 -m index_gap.chronology_grade "$I/chronology-results"
diff -qr "$I/chronology-results" index_gap/chronology-results
python3 -m index_gap.audit_chronology_grade "$I/chronology-check.json"
cmp "$I/chronology-check.json" index_gap/chronology-check.json
python3 -m index_gap.chronology_links "$I/chronology-context"
diff -qr "$I/chronology-context" index_gap/chronology-context
python3 - <<'PY'
from index_gap.chronology_report import tables,verify_workbook
from pathlib import Path
import json
root=Path("index_gap")
folder=root/"chronology-report"
result=verify_workbook(folder/"RG22-chronology.xlsx",tables(root))
assert result==json.loads((folder/"check.json").read_text())
print(result)
PY
find "$I" -type f|wc -l
```

### 只复核最难的 10 条

如只关心整秒间可能遗漏的方向，本段可单独执行。读取已有的 [1,701 条包络](millis-cover/envelopes.csv)，直接下载覆盖上述 10 条的 11 个逐笔日包，合计 253,533,113 字节。一次按有效成交区间切分，一次用不同的 CSV 解码器按每毫秒推进两个指针。比较每对参考价及其成交时间。这一步信任上述 1,701 条范围，完整重建见后文。

```bash
python3 -m index_gap.millis_ticks "$W/short-zips" "$W/short-check"
diff -qr "$W/short-check" index_gap/millis-ticks
python3 - "$W/short-zips" <<'PY'
from pathlib import Path
import sys
from index_gap.audit_millis import residual,rows,HERE
need=[int(x["t"]) for x in rows(HERE/"millis-cover/envelopes.csv") if x["need_ticks"]=="1"]
counts,days=residual(Path(sys.argv[1]),need)
assert (len(counts),days)==(10,11)
PY
```

## 全量重建

完整复核还包括前述独立的正序对照段。该段用临时目录，与下面公共行情的目录互不影响。

从这里开始按顺序执行。原始实验至波段漏报段约需 22 GB 公网下载。含配对复核合计约 54 GB 流量，另需几个 GB 的临时空间、足够的内存、curl 和 g++。币安官方摘要或数据改变时核对会中止，请保留原始报错。逐笔日包按天解析，只保留指定秒和抽查样本。为了防止覆盖历史结果，各程序都写到新位置。已存输入继续从本次检出读取，另行重建的结果逐个与该版本比较。多次重做时需给新输出目录，已核验的缓存可复用。

### 分钟、候选、拟合和两档成绩

前一份求解器由 SciPy 调用 HiGHS。交叉验证使用独立安装到 extra 的 CP-SAT，避免改变原科学计算环境。首段的训练标签来自分钟，逐笔路径来自先前的 [RG19](../onset_clock/README.md)，后文再从原始数据重做。这里另外核验 18 个日包。不同数学库可能影响浮点数尾数，发生差异须定位，不能用重写摘要消除。

```bash
python3 -m pip install --no-cache-dir --no-deps --target "$W/extra" --only-binary=:all: \
  ortools==9.14.6206 protobuf==6.31.1 absl-py==2.5.1 immutabledict==4.3.1
export I="$W/out" IW="$W/ix"
mkdir "$I" "$IW"
python3 -m onset_clock.source "$W/months" "$W/input"
cmp "$W/input/source.json" onset_clock/months.json
cmp "$W/input/settlements.csv" onset_clock/settlements.csv
python3 -m onset_clock.audit_minute "$W/months" "$W/input" "$W/verified-minutes.json"
cmp "$W/verified-minutes.json" onset_clock/checks/verified-minutes.json
python3 -m onset_clock.predict "$W/input" "$IW/upstream"
diff -qr "$IW/upstream" onset_clock/locked
python3 -m onset_clock.audit_lock "$W/input" "$IW/upstream-audit.json"
cmp "$IW/upstream-audit.json" onset_clock/checks/verified-lock.json
python3 -m onset_clock.audit_prefix "$W/input" "$IW/upstream-prefix.json"
cmp "$IW/upstream-prefix.json" onset_clock/checks/prefix.json
echo "Original calendar matched three ways"
python3 -m index_gap.index "$IW/zips" "$IW/index.npy" "$I/index-source"
python3 -m index_gap.audit_source "$IW/zips" "$IW/index.npy" "$I/index-source" "$IW" "$I/source-check.json"
python3 -m index_gap.daily "$IW/index.npy" "$IW/daily" "$IW/repaired.npy" "$I/day-check"
python3 -m index_gap.forecast "$W/input" "$IW/index.npy" original "$I/locked"
python3 -m index_gap.forecast "$W/input" "$IW/repaired.npy" repaired "$I/restored"
python3 -u -m index_gap.audit_forecast "$W/input" "$IW/index.npy" original "$I/locked" "$I/original-check.json"
python3 -u -m index_gap.audit_forecast "$W/input" "$IW/repaired.npy" repaired "$I/restored" "$I/restored-check.json"
python3 -m index_gap.paths "$W/input" "$I/minute-check"
python3 -u -m index_gap.trades "$IW/trades" "$I/minute-check" "$I/direct"
python3 -m index_gap.grade "$I/results"
python3 -m index_gap.compare "$I/results" "$I/comparison"
python3 -m index_gap.waves "$I/coverage"
python3 -m index_gap.ceiling "$I/results" "$I/limits.csv"
python3 -m index_gap.audit_grade "$I/grade-check.json"
python3 -m index_gap.audit_compare "$I/comparison-check.json"
python3 -m index_gap.audit_waves "$W/input" "$I/wave-check.json"
PYTHONPATH="$W/extra" python3 -m index_gap.audit_ceiling "$I/limit-check.json"
python3 -m index_gap.timing "$I/timing-lock.csv"
python3 -m index_gap.audit_timing "$I/timing-lock.csv" "$I/timing-check.json"
python3 -m index_gap.timing_grade "$I/timing-results"
python3 -m index_gap.timing_compare "$I/timing-results"
python3 -m index_gap.timing_waves "$I/timing-results"
python3 -m index_gap.audit_timing_grade "$I/timing-grade-check.json"
python3 -m index_gap.audit_timing_comparison "$I/timing-comparison-check.json"
python3 -m index_gap.distance "$I/distance"
PYTHONPATH="$W/extra" python3 -m index_gap.audit_distance "$I/distance" "$I/distance-check.json"
for d in index-source day-check locked restored minute-check direct results comparison coverage timing-results distance;do diff -qr "$I/$d" "index_gap/$d";done
for f in "$I"/*.json "$I"/*.csv;do cmp "$f" "index_gap/${f##*/}";done
find "$I" -type f | wc -l
```

### 全部 812 天和毫秒复核

此处按已登记的日期和哈希复取交易 ZIP。第一步支持中断后复用已校验的逐秒缓存，原包及解码结果都需通过核验。需要更低并发时可设 RG22_WORKERS=1。这里解码的 812 个日期是 RG19 档案覆盖的子集，不计为新增交易日。以下会重做逐秒检查及所有毫秒包络，重新下载 11 个疑难日包。若已完成前面的轻量复核，也可用新的符号链接将 IW/mszips 指向 W/short-zips 复用原包。

```bash
g++ -O3 -std=c++17 -Wall -Wextra -Werror spot/prints/decode.cpp -o "$IW/decode"
python3 -m index_gap.seconds_source "$IW/decode" "$IW/seconds" "$IW/trades" "$I/seconds-days.csv"
cmp "$I/seconds-days.csv" index_gap/seconds-days.csv
python3 -m index_gap.seconds "$IW/seconds" "$I/seconds-market"
python3 -m index_gap.seconds_grade "$I/seconds-market" "$I/seconds-results"
python3 -m index_gap.audit_seconds "$IW/seconds" "$I/seconds-market" "$I/seconds-path-check.json"
python3 -m index_gap.audit_seconds_grade "$I/seconds-market" "$I/seconds-results" "$I/seconds-grade-check.json"
for i in seconds-market seconds-results;do diff -qr "$I/$i" "index_gap/$i";done
for i in seconds-path-check.json seconds-grade-check.json;do cmp "$I/$i" "index_gap/$i";done
python3 -m index_gap.millis_cover "$IW/seconds" "$I/millis-cover"
python3 -u -m index_gap.millis_ticks "$IW/mszips" "$I/millis-ticks"
python3 -m index_gap.millis_grade "$IW/seconds" "$I/millis-results"
python3 -u -m index_gap.audit_millis "$IW/seconds" "$IW/mszips" "$I/millis-check.json"
for d in millis-cover millis-ticks millis-results;do diff -qr "$I/$d" "index_gap/$d";done
cmp "$I/millis-check.json" index_gap/millis-check.json
find "$I" -type f | wc -l
```

应先后看到 58 和 76 个重建文件。76 个均逐个比较，另有独立的近期抽查。记录中的 t 是触发分钟起点的 UTC 毫秒。lag 从 t 算，wait 从一分钟后的判断结束算，二者单位均为秒。entry 和 end 为 0.01 USDT 的整数倍。触线相对计划收到时刻计算，未触为 −1。注意 [逐秒上限](seconds-results/bounds.csv) 的 always_max_70 仅为正确数量乘 10 除 7 取整的算术界，若大于 n 还要受 n 限制。表格已取两者较小值。分组峰值对应的时刻可以不同，多空共同限制应读 [sides.csv](millis-results/sides.csv)。

### 补充核对每个波段停在哪一步

这一步复用上面的分钟输入。重建每个波段在各阶段仍可收到的时点数和方向组成，再按每分钟逐一回查。这里增加 4 个文件，总计 80 个。未重新发出信号。

```bash
python3 -m index_gap.attrition "$W/input" "$I/attrition"
python3 -m index_gap.audit_attrition "$W/input" "$I/attrition-check.json"
diff -qr "$I/attrition" index_gap/attrition
cmp "$I/attrition-check.json" index_gap/attrition-check.json
find "$I" -type f | wc -l
```

### 配对复核与档案差异

继续沿用 I 和 IW。先校验同侧配对表，再从公开日包复原每分钟第一笔，最后按固定时点比较方向。需要另下载约 31.86 GB 的逐笔 ZIP，已有的少数整日包会被复用。这里同上面的 812 天有重叠，交易量不能相加。程序不在磁盘保存全量 ZIP。缓存中只留逐日的分钟首价、时间、笔数和摘要。重用缓存会检查派生数据摘要，若要再验证远端档案须换空目录。1096 个 SHA-256 中有 1089 个与前几轮固定记录交叉，7 个从官方校验文件补全。本段重建 24 个文件。若按顺序运行，含前面 80 个合计 104 个。

```bash
python3 -m index_gap.rank_lock "$I/rank-lock"
python3 -m index_gap.audit_rank_lock "$I/rank-lock-check.json"
diff -qr "$I/rank-lock" index_gap/rank-lock
cmp "$I/rank-lock-check.json" index_gap/rank-lock-check.json
g++ -std=c++17 -O3 -Wall -Wextra -Werror index_gap/minute_first.cpp -o "$IW/minute_first"
python3 -u -m index_gap.rank_source "$IW/decode" "$IW/minute_first" "$IW/minutes" "$I/rank-days.csv" "$IW/trades" "$IW/mszips"
cmp "$I/rank-days.csv" index_gap/rank-days.csv
python3 -m index_gap.rank_pack "$W/input" "$IW/minutes" "$I/rank-market"
diff -qr "$I/rank-market" index_gap/rank-market
python3 -m index_gap.audit_rank_market "$I/rank-candles-check.json" "$W/input"
cmp "$I/rank-candles-check.json" index_gap/rank-candles-check.json
python3 -m index_gap.rank_grade "$I/rank-results"
diff -qr "$I/rank-results" index_gap/rank-results
python3 -m index_gap.audit_rank_grade "$I/rank-score-check.json"
cmp "$I/rank-score-check.json" index_gap/rank-score-check.json
python3 -m index_gap.audit_rank_market "$I/rank-grid-check.json"
cmp "$I/rank-grid-check.json" index_gap/rank-grid-check.json
python3 -m index_gap.quote_check "$W/input" "$I/quote-impact"
diff -qr "$I/quote-impact" index_gap/quote-impact
python3 -m index_gap.audit_quotes "$I/quote-check.json"
cmp "$I/quote-check.json" index_gap/quote-check.json
find "$I" -type f | wc -l
```

[预案](RANK_PAIRS.md)的配对时间与[资料对账](QUOTE_CHECK.md)完全相同。未通过组包含被匹配的较早对照。判向看 side，正一为多，负一为空。基线 fade60 取触发分钟之前 60 分钟的收盘价减触发分钟收盘价的符号。pairs.csv.gz 里前缀 c_ 代表较早对照，gap_minutes 为二者相隔分钟，month 用通过者 UTC 月。lag 180、360 对应判断后等 2、5 分钟，表中所有以 _ms 结尾的时间戳为 UTC 毫秒，价格整数除以 100 得 USDT。多空分组沿用旧方向，即使基线在同刻方向相反也不换组。

压缩文件 first.npz 以 2023-12-01 00:00 UTC 起的每分钟为一行。delay 为首笔相对分钟开始的毫秒数。60000 表示全分钟无交易，达到 10000 则该价格不能用于十秒内取价。price 和 count 使用无符号整数，相减前须转为有符号 64 位。suspect 标出原逐笔与分钟开盘或笔数差异，具体值见 exceptions.csv。原始日包仍须按地址另取，不能从压缩结果复原原始成交。

## 重建展示文件

图使用 Debian 的 fonts-noto-cjk 字体包，在 /usr/share/fonts/opentype/noto 中读取简体中文字体。工作簿和图从发布的表格生成。优先比较逐格内容和数值，字体与绘图环境可能改变文件二进制。

```bash
mkdir "$W/charts"
python3 -W error::UserWarning -m index_gap.figures index_gap "$W/charts"
python3 -m index_gap.book index_gap "$W/RG22.xlsx" "$W/book-check.json"
cmp "$W/book-check.json" index_gap/book-check.json
python3 -W error::UserWarning -m index_gap.rank_figure index_gap "$W/rank.png"
python3 -m index_gap.rank_book index_gap "$W/RG22-rank.xlsx" "$W/rank-book-check.json"
cmp "$W/rank-book-check.json" index_gap/rank-book-check.json
python3 -W error::UserWarning -m index_gap.chronology_report index_gap "$W/chronology-report"
cmp "$W/chronology-report/check.json" index_gap/chronology-report/check.json
git status --porcelain
```
