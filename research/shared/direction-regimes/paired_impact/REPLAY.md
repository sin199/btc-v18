# 如何复算 RG20 至 RG20E

[研究结论](README.md) · [RG19 原始数据与基线](../onset_clock/REPLAY.md) · [验证程序](review.py)

从干净的研究分支开始。所有命令在同一 Bash 会话中依次执行。固定环境为 Linux、Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、scikit-learn 1.8.0。工作簿部分另用 XlsxWriter 3.2.9、openpyxl 3.1.5。编译行情解码器需要 g++ 和 C++17。下载只用 curl 读取币安公开归档。无密钥、无账户、无推送。

## 一、离线核实 GitHub 中的研究成果

```bash
set -euo pipefail
git clone --single-branch --depth=1 --filter=blob:none --sparse --branch research/paired-impact-dd562f0 https://github.com/sin199/btc-v18.git btc-rg20
cd btc-rg20
git sparse-checkout set --no-cone '/research/shared/direction-regimes/*'
cd research/shared/direction-regimes
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=2 NUMEXPR_NUM_THREADS=1
python3 -S -m paired_impact.review
python3 -m unittest paired_impact.test_pair paired_impact.test_measure paired_impact.test_delivery paired_impact.selector.test_select paired_impact.selector.test_sweep paired_impact.early.test_target paired_impact.early.test_result paired_impact.early.test_limits paired_impact.early.polling.test_inbox paired_impact.contrast.test_contrast
python3 -m paired_impact.review full
```

- 标准库入口核对本目录总摘要、37 份分阶段清单和 [RG19 文件版本](../onset_clock/REVIEW.sha256)。独立按 Decimal 账本复算原始判断，还重放 147 次中断以及过期和重复事件。
- 43 项单元测试与 full 模式覆盖模型重放、锁定得分、两个方向、时点交叉对照、月度重抽、波段遗漏、延迟、轮询、删减极限和 N 的计分。取价使用已提交的可核对价格或秒级记录。输出写进自动清理的临时目录。对固定文件先核验哈希，对新生成的数值表允许微量浮点误差，整数规划的等价解另验上下界。
- 旧版 [selector/waves.py](selector/waves.py) 单独调用内置检查可能找不到 ROOT，完整模式改用 [check_waves.py](selector/check_waves.py) 反向核算 10,314 段行情、1,877 条匹配和 288 组统计。旧版 B 的解码入口有 NumPy 整数转 JSON 问题，使用 [stagger/decode.py](stagger/decode.py)。两处旧实现均保留。
- 这一步验证公开输入能否推出报告，不能证明历史行情在现实中何时抵达，也没有在这一步重新下载原始逐笔。

## 二、从月包重新生成分钟输入、逐期训练及工作簿

工作目录 W 选择新的可写可执行卷。保留下面的文件名，部分 gzip 文件头含文件名。若环境不同，先逐字段比较解压内容及浮点输出，保留所见差异。

```bash
W=$(mktemp -d)
python3 -m onset_clock.source "$W/months" "$W/input"
cmp "$W/input/source.json" onset_clock/months.json
cmp "$W/input/settlements.csv" onset_clock/settlements.csv
python3 -m onset_clock.audit_minute "$W/months" "$W/input" "$W/verified-minutes.json"
cmp "$W/verified-minutes.json" onset_clock/checks/verified-minutes.json
python3 -m paired_impact.stagger.lock "$W/input" "$W/b-lock"
diff -qr paired_impact/stagger/locked "$W/b-lock"
python3 -m paired_impact.selector.choose extract "$W/input" "$W/inputs.csv.gz"
cmp "$W/inputs.csv.gz" paired_impact/selector/inputs.csv.gz
python3 -m paired_impact.early.learn fit "$W/input" "$W/d-model"
diff -qr paired_impact/early/model "$W/d-model"
python3 -m paired_impact.early.polling.inbox extract "$W/input" "$W/bars.csv.gz"
cmp "$W/bars.csv.gz" paired_impact/early/polling/bars.csv.gz
python3 -m paired_impact.contrast.calibration extract "$W/input" "$W/minutes.csv.gz"
cmp "$W/minutes.csv.gz" paired_impact/contrast/minutes.csv.gz
python3 -m paired_impact.early.appendix "$W/RG20D.xlsx" "$W/cells.json"
cmp "$W/RG20D.xlsx" paired_impact/early/RG20D.xlsx
cmp "$W/cells.json" paired_impact/early/appendix.json
echo 'verified from monthly inputs'
```

数据为 2021 年 12 月至 2026 年 11 月的 BTCUSDT 永续、现货、标记价及资金费 240 个官方月包，标记价另含 2026-06-29 日包。复核逐条检查时间与价格、成交量、主动买入、成交笔数、结算戳和数据缺口。月包阶段重建 B 的时点、C 的候选、D 的历史训练与轮询输入、E 的分钟标签。工作簿从公开表重编和回读核对。首次从历史训练时仍依据此前登记的 RG19 特征与参数。

## 三、重新读取 RG20E 的新增逐笔

以下在第二步之后执行。E 中与 D 重合的价格按已冻结原表逐项核对。新时点独立提取日包，用两套解码器核对每个所用秒，再按 UTC 分钟重建价格和触线。日包较大，缓存目录按实验分开。若网络中断，保留通过摘要校验的日缓存，跳过已完成的阶段。若官方版本变动，停止与原版的等同认定。

```bash
g++ -O3 -std=c++17 -Wall -Wextra -Werror spot/prints/decode.cpp -o "$W/decode"
python3 - "$W/proofs" <<'PYTHON'
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from premium.calendar import proof
from paired_impact.contrast.archive import jobs
p = Path(sys.argv[1])
p.mkdir(exist_ok=True)
with ThreadPoolExecutor(5) as pool:
    observed = list(pool.map(lambda item: proof(p, item[0]), jobs()))
if observed != [(d,u,h) for d,u,h,_ in jobs()]:
    raise ValueError("new daily digest")
PYTHON
python3 -m paired_impact.contrast.archive register "$W/proofs" "$W/days.csv"
cmp "$W/days.csv" paired_impact/contrast/days.csv
python3 -u -m paired_impact.contrast.archive decode "$W/decode" "$W/e-parts" "$W/tape.csv"
cmp "$W/tape.csv" paired_impact/contrast/tape.csv
python3 -m paired_impact.contrast.market "$W/e-parts" "$W/tape.csv" "$W/input" "$W/e-market"
diff -qr "$W/e-market" paired_impact/contrast/market
python3 -m paired_impact.contrast.audit_market "$W/input" "$W/proofs" "$W/e-parts" "$W/tape.csv" "$W/e-market" "$W/e-check.json"
cmp "$W/e-check.json" paired_impact/contrast/market-check.json
echo "E public price verification passed"
```

## 早期原始数据的来源

- A 的 [现货秒线](archives.csv)由 [archives.run](archives.py) 核对，永续用 RG19 的 days 缓存。[readers.run](readers.py) 生成双市场输入。[36 日原始逐笔抽查](SOURCES.md)和[原始清单](trades.csv)单独记录。请勿把合并成交条数当成原始成交笔数。
- B、C、D 分别参照 [B 时点和日包](stagger/days.csv)、[C](selector/days.csv)、[D](early/routes/days.csv)。从各自的登记清单使用 stagger.decode、selector.archives 的 decode、early.archive 的 decode 取得新增缓存，再运行对应的 stagger.market、selector.quotes、early.market。三个取价入口的参数依次为各自的秒缓存、逐笔摘要表、第二步 input 目录及新输出目录。涉及旧时点时仍核对既有报价。
- 上述早期归档的全量原始重读不属于 full 的范围。目录中保存逐日摘要、研究输入和输出，不重新分发原始 ZIP。所有检验使用已反复研究的历史，按时间切分不能把它变为新的前瞻样本。
