# 从 GitHub 重建结果

所有路径相对于 `research/shared/direction-regimes`。仅需 Git、Bash、curl、GNU coreutils、Python 和公开行情。程序不要求配置交易所密钥。请从仓库外提供独立缓存，产物写入新的目录，不覆盖原结果。

## 只验证已发布文件

```bash
git clone --single-branch --branch research/direction-regimes-0c368e6 --sparse https://github.com/sin199/btc-v18.git btc-rg
cd btc-rg
git sparse-checkout set research/shared/direction-regimes
git rev-parse HEAD
cd research/shared/direction-regimes
work=$(mktemp -d)
python3 -m venv "$work/env"
source "$work/env/bin/activate"
python3 -m pip install -r requirements.txt
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
for manifest in *.sha256
do
    sha256sum -c --quiet "$manifest" || exit 1
done
python3 -B -W error -m unittest test_before test_after depth.test_depth depth.test_health delivery.test_limits delivery.test_filter
```

使用 Linux x86-64 与 Python 3.12.14 运行。准确版本见 [依赖](requirements.txt)。校验清单覆盖方案、代码、输入记录、锁定的预测、结果与复核。不同数值库、压缩库、时区库或硬件可能造成极小浮点或压缩字节差异，需查明差异发生在哪个步骤。勿使用 `python -O`，复算包含运行期断言。

## 从来源复算

接续上面的工作目录。建议保留至少 4 GB 可用空间，首次需从 [Binance 公开归档](https://data.binance.vision/) 获取数据及官方校验文件。已验证的行情缓存可重用，输出目录每次新建。

```bash
bash replay.sh "$work/cache" "$work/full" && bash extras.sh "$work/cache" "$work/extra"
```

[主程序](replay.sh)在每个阶段比较文件，与仓库不一致即中止。[附加程序](extras.sh)使用验证过的同一行情缓存复核上界、筛选和盘口质量。后续轮次会读取已发布的前置锁定文件，主程序已先与复算后的输出逐一比较。只运行附加程序不能证明前一阶段的模型拟合一致。

- `cache/raw` 为[355 个月包](sources.csv)和派生数组。目标市场为币安 USDⓈ-M BTCUSDT 永续，另有 BTCUSDT 现货、币本位 BTCUSD_PERP、目标标记价和资金费。时间为 UTC，跨单位的现货时间戳按月转为毫秒。[完整性记录](archives.json)含每个系列的缺口及零量计数。轴上 3,110,400 根目标永续分钟中 367 根零量，不能据此构造有量信号。
- `cache/daily` 为[七个日期的检查](daily.csv)。仅比对档案，不回填空白。`cache/book` 为[盘口日包](depth/sources.csv)。[四个缺包日期](depth/missing.csv)原样保留，重建时不会因以后补档自动改变样本。
- 任何官方文件的摘要不符应当中止并记录差别。如果归档被更新，保留此版本并另建可追溯的数据版本。没有把整份行情、未到期前瞻数据、个人凭证或账户内容放进本目录。
- 复算顺序为 RG01 的输入、训练、排名、成本及覆盖，RG02 的错开时钟与提前标签，RG03 的盘口、回归及配对。独立程序见 [RG01 说明](AUDIT.md)、[RG02](phase/verify.py)、[RG03 原始盘口](depth/audit_book.py)与[RG03 计分](depth/verify.py)。附加验证见[离线筛选](delivery/check_filter.py)、[整数规划](delivery/verify.py)、[逐格质量](depth/check_health.py)。

本次在重新检出远端代码的目录中复跑，主脚本对应 [b9a252a8](https://github.com/sin199/btc-v18/commit/b9a252a8c904a40b4269b1ace687ac4d08edb6b2)，附加脚本对应 [8cc2dcfc](https://github.com/sin199/btc-v18/commit/8cc2dcfc4e7bd2656ca80782f95137e685a15a42)。复用了已下载且校验通过的公开压缩包和校验文件，重新生成分钟数组和结果。两阶段文件比较通过。复算可发现实现或记录差异，无法提供新市场样本。

## 只重建图表与中文检查表

不需要重新下载市场数据。使用已提交的表格，另安装[制图与表格依赖](review/requirements.txt)。图形需要 Noto Sans CJK Regular 和 Bold 的 TTC 字体文件。可通过 `RG_FONT_DIR` 指定目录，默认目录为 `/usr/share/fonts/opentype/noto`。

```bash
python3 -m pip install -r review/requirements.txt
python3 -B -W error -m review.workbook "$work/RG03.xlsx"
python3 -B -W error -m review.mobile "$work/summary.png"
cmp review/RG03.xlsx "$work/RG03.xlsx"
cmp review/summary.png "$work/summary.png"
```

[工作簿生成程序](review/workbook.py)重新读取输出，核对原始时点唯一性、保留和排除数量，使用三组起止价格重新计算配对条目的严格多空结果。工作簿为静态表，无公式、宏或对外数据连接。图像像素会受字体和渲染库版本影响。
