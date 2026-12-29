# RG21 复算与抽查

[研究结论](README.md) · [预案](PLAN.md) · [独立复核入口](review.py) · [方向名单初筛](FILTER.md)

## 先在本地查账

在新的 Linux 目录中操作。以下稀疏检出只取研究所需的目录，保留已有的历史参考。精确引用一版结果时记录下面打印的提交号。所有命令均从 direction-regimes 执行。若只想迅速核对主数字，克隆后执行首条 Python 命令即可。它只用标准库核对文件摘要、分母、两档首触和半小时多空、严格提前和逐条成本，不访问网络。

```bash
set -euo pipefail
git clone --single-branch --depth=1 --filter=blob:none --sparse --branch research/ny-close-d025268 https://github.com/sin199/btc-v18.git btc-rg21
cd btc-rg21
git sparse-checkout set --no-cone '/research/shared/direction-regimes/*'
cd research/shared/direction-regimes
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=2 NUMEXPR_NUM_THREADS=1
git rev-parse HEAD
python3 -S -m ny_close.review
```

本轮在 CPython 3.12.14、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、scikit-learn 1.8.0 下执行。工作簿用 XlsxWriter 3.2.9 写入，openpyxl 3.1.5 读回，图用 matplotlib 3.10.8。Linux 需含 IANA 时区库。以下安装到可选的独立环境。下文用 W 指向新的、可执行二进制程序的临时目录，请保留该变量直至复算结束。

```bash
export W="$(mktemp -d)"
python3 -m venv "$W/venv"
source "$W/venv/bin/activate"
python3 -m pip install numpy==2.3.5 pandas==2.2.3 scipy==1.17.0 scikit-learn==1.8.0 \
  XlsxWriter==3.2.9 openpyxl==3.1.5 matplotlib==3.10.8 fonttools==4.69.1
python3 -m unittest discover -s ny_close -t .
python3 -m ny_close.review full
python3 -m ny_close.review book
```

full 用已发布的训练样本和标签重新拟合两个方向，核对原方向和迟到重算。它还从独立取价表和波段参考重做评分、月度配对抽样、上限、分钟界限核对、机会与方向的 AUC，以及整点对比。book 逐格读回。以上都不需要下载交易 ZIP。它们不能单独证明原始行情来源，后面有两种查证方式。

## 只重新取一天

此选项只需要 curl 和 Python 标准库。默认只取指定一天及它的官方校验文件，不写入仓库。也可把已经下载的同一天交易 ZIP 路径传给 --zip，使用锁定的摘要离线复核。

```bash
python3 -S -m ny_close.spotcheck 2024-03-11
```

日期选自 [782 日日历](days.csv)。工具独立解析 ZIP，按单笔成交的先后顺序重查两个时点、七档延迟的首笔、主动买卖方向、成交时间和首触。输出中 t 为触发分钟的 UTC 毫秒，lag 从 t 起计算，entry 和 end 单位为 0.01 USDT。hit_sec 以模拟到达为零秒，−1 表示无触线。first_side 的 1 为先涨、−1 为先跌，0 可能是无触线、同秒双触或缺入口。提前条件的锚点沿用分钟表，另列逐笔重建的锚点差异。编号跳号独立核对，不推断未发布的成交。

跨夏令时抽查需要再取 14 个 ZIP。固定样本首尾以及美东偏移变化前最后一个、变化后第一个工作日。独立读取交易文件，不读取 C++ 解码结果。

```bash
python3 -S -m ny_close.spotcheck boundaries --out "$W/spot-check.json"
cmp "$W/spot-check.json" ny_close/spot-check.json
```

## 用两个不同的求解器核对能否达标

[同时达标](JOINT.md)的初算包含在 full 中。CP-SAT 复核只需已经公布的逐条账本，额外依赖可装在临时子目录。以下版本已在本轮运行。求解器只写目标值，不输出按未来结果挑选的提醒。

```bash
python3 -m pip install --no-cache-dir --no-deps --target "$W/extra" --only-binary=:all: ortools==9.14.6206 protobuf==6.31.1 absl-py==2.5.1 immutabledict==4.3.1
PYTHONPATH="$W/extra" python3 -m ny_close.audit_joint ny_close/results ny_close/joint.csv "$W/joint-check.json"
cmp "$W/joint-check.json" ny_close/joint-check.json
```

## 从币安公开归档全部重建

下列步骤按顺序执行。需要 curl、g++ 支持 C++17、数 GB 临时空间及能访问 data.binance.vision 的网络。主实验逐笔步骤约需 27 GB 网络流量，可只做前面的抽查。不得用 Python 的 -O。若来源变化或下载失败，停止对应结论并保留错误。

先取 2021 年 12 月至 2026 年 11 月的月包及一份缺漏标记价补包，核对资金费、时点、价量字段及训练输入。归档名、来源和摘要见 [月包清单](../onset_clock/months.json)。

```bash
python3 -m onset_clock.source "$W/months" "$W/input"
cmp "$W/input/source.json" onset_clock/months.json
cmp "$W/input/settlements.csv" onset_clock/settlements.csv
python3 -m onset_clock.audit_minute "$W/months" "$W/input" "$W/verified-minutes.json"
cmp "$W/verified-minutes.json" onset_clock/checks/verified-minutes.json
```

重建预定日历、方向、训练标签、完整行情波段计数、分钟上限和旧方案检查，再编译解码器并锁定逐笔日包摘要。预案和阶段清单固定引用归档内的文件，下面先逐项验证重新生成的副本。

```bash
python3 -m ny_close.forecast "$W/input" "$W/locked"
diff -qr "$W/locked" ny_close/locked
python3 -m ny_close.audit_forecast "$W/input" "$W/locked" "$W/forecast-check.json"
python3 -m ny_close.training extract "$W/input" "$W/targets.csv.gz"
cmp "$W/targets.csv.gz" ny_close/targets.csv.gz
python3 -m ny_close.training check "$W/targets.csv.gz" "$W/retrained.json"
python3 -m ny_close.coverage "$W/coverage"
python3 -m ny_close.audit_coverage "$W/input" "$W/coverage" "$W/coverage-check.json"
python3 -m ny_close.envelope "$W/input" "$W/screen"
python3 -m ny_close.audit_envelope "$W/input" "$W/screen" "$W/screen-check.json"
python3 -m ny_close.transfer vintage "$W/input" "$W/vintage"
python3 -m ny_close.audit_transfer "$W/input" "$W/vintage" "$W/vintage-check.json"
g++ -O3 -std=c++17 -Wall -Wextra -Werror spot/prints/decode.cpp -o "$W/decode"
python3 -m ny_close.archive register "$W/proofs" "$W/days.csv"
cmp "$W/days.csv" ny_close/days.csv
for file in forecast-check.json retrained.json coverage coverage-check.json screen screen-check.json vintage vintage-check.json
do
  diff -qr "$W/$file" "ny_close/$file"
done
```

按日取交易 ZIP，核对官方 SHA-256 后分别解析。只缓存已锁定的两个区间。可设置 NY_WORKERS 控制并发，默认 5。中断后保留 ny-parts，若 tape.csv 尚未生成，可在同一工作目录重试该步。重试时会重查已保存片段。

```bash
python3 -u -m ny_close.archive decode "$W/decode" "$W/ny-parts" "$W/tape.csv"
cmp "$W/tape.csv" ny_close/tape.csv
python3 -m ny_close.market "$W/ny-parts" "$W/tape.csv" "$W/input" "$W/market"
python3 -m ny_close.audit_market "$W/ny-parts" "$W/tape.csv" "$W/proofs" "$W/input" "$W/market" "$W/price-check.json"
```

对同一档结果做覆盖、成本、基线和敏感性对照。第二种计算路径对逐行账本、抽样、数量上限、跨时期检查和整点诊断进行核验。

```bash
python3 -m ny_close.measure "$W/market" "$W/results"
python3 -m ny_close.comparison "$W/results" "$W/comparison.csv"
python3 -m ny_close.limits "$W/market" "$W/limits.csv"
python3 -m ny_close.joint "$W/market" "$W/joint.csv"
python3 -m ny_close.transfer current "$W/market" "$W/observed"
python3 -m ny_close.mechanism "$W/input" "$W/tape.csv" "$W/ny-parts" "$W/mechanism"
python3 -m ny_close.discrimination "$W/market" "$W/discrimination"
python3 -m ny_close.audit_ledger "$W/market" "$W/results" "$W/ledger-check.json"
python3 -m ny_close.audit_comparison "$W/results" "$W/comparison.csv" "$W/comparison-check.json"
python3 -m ny_close.audit_limits "$W/market" "$W/limits.csv" "$W/limit-check.json"
python3 -m ny_close.audit_transfer "$W/input" "$W/observed" "$W/current-check.json" "$W/market"
python3 -m ny_close.audit_mechanism "$W/input" "$W/proofs" "$W/tape.csv" "$W/ny-parts" "$W/mechanism" "$W/mechanism-check.json"
python3 -m ny_close.audit_discrimination "$W/market" "$W/discrimination" "$W/discrimination-check.json"
for p in market price-check.json results comparison.csv limits.csv joint.csv observed mechanism discrimination \
         ledger-check.json comparison-check.json limit-check.json current-check.json mechanism-check.json discrimination-check.json
do
  diff -qr "$W/$p" "ny_close/$p"
done
```

要复查临时结果上的 CP-SAT，可在已安装前述额外依赖后，另换一个新输出文件名执行下列命令。

```bash
PYTHONPATH="$W/extra" python3 -m ny_close.audit_joint "$W/results" "$W/joint.csv" "$W/joint-raw.json"
cmp "$W/joint-raw.json" ny_close/joint-check.json
```

## 单独复核 2020 年 1 月至 2021 年 11 月

这是[看到基线后另行登记的早期资料复核](history/PLAN.md)。只复算原有 50 分钟反向规则和它的对照。方向模型的训练、主窗和近期分母均不变。需要再下载[早期月包和 500 个工作日 ZIP](history/sources.csv)，其中[逐笔文件](history/tape.csv)合计约 11.83 GB。使用上文同一解码器和临时工作目录。最后两条命令对照无方向输入的[日历上限](CAPACITY.md)。如果只想核对已发布的逐条记分，前面的 full 已覆盖早期账本、月报和区间，无需运行这一步。

```bash
export HWD="$W/hist"
mkdir "$HWD"
python3 -m ny_close.history.sources "$HWD/cache" "$HWD/sources.csv"
python3 -m ny_close.history.calls "$HWD/cache" "$HWD/locked"
python3 -m ny_close.history.audit_calls "$HWD/cache" "$HWD/locked" "$HWD/input-check.json"
python3 -u -m ny_close.history.tape "$W/decode" "$HWD/seconds" "$HWD/tape.csv"
python3 -m ny_close.history.quotes "$HWD/cache" "$HWD/seconds" "$HWD/tape.csv" "$HWD/market"
python3 -m ny_close.history.audit_quotes "$HWD/cache" "$HWD/seconds" "$HWD/tape.csv" "$HWD/market" "$HWD/price-check.json"
python3 -m ny_close.history.grade "$HWD/market" "$HWD/results"
python3 -m ny_close.history.audit_grade "$HWD/market" "$HWD/results" "$HWD/results-check.json"
for p in sources.csv locked input-check.json tape.csv market price-check.json results results-check.json
do
  diff -qr "$HWD/$p" "ny_close/history/$p"
done
python3 -m ny_close.capacity test "$W/input" "$HWD/cache" "$W/capacity"
python3 -m ny_close.audit_capacity "$W/input" "$HWD/cache" "$W/capacity" "$W/capacity-check.json"
diff -qr "$W/capacity" ny_close/capacity
cmp "$W/capacity-check.json" ny_close/capacity-check.json
```

## 重新生成展示文件

图形脚本使用 Linux 的 /usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc 和同目录的 Bold 字体。用 fontTools 4.69.1 将本报告所用的简体中文字符临时转成 TrueType 曲线，便于在 PDF 中查找和复制文字。工作簿核对数值、文本、标题、页序及行列规模，不要求不同软件版本生成同样的 ZIP 字节。

```bash
python3 -m ny_close.book ny_close "$W/RG21.xlsx" "$W/book-check.json"
diff -q "$W/book-check.json" ny_close/book-check.json
python3 -m ny_close.figures ny_close "$W"
```

同一环境下可按上面的 diff 逐份对照。底层库或平台变化可能导致压缩字节、优化器浮点末位和图片像素不同。先检查来源摘要、日期和分母，再对逐行数值进行比较，不能把有实质差异的输出当成复现成功。大部分写入函数只接受新目录或新文件。已有结果保持不动，重跑时从新的 W 开始。
