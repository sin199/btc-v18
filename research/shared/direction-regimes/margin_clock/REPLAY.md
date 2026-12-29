# RG-M1 复算与接手

只读历史模拟，所有命令在 Linux 的 Bash 下测试。没有账户、密钥、下单、看板或通知接口。保留本目录外所有原文件。[读结论](README.md) · [规则](SPEC.md) · [半量检查](PAIR.md) · [固定门槛上限](CUTS.md)

## 只取必要文件

```bash
git clone --quiet --single-branch --depth=1 --filter=blob:none --no-checkout \
  --branch research/margin-clock-bafcc5c https://github.com/sin199/btc-v18.git btc-m
cd btc-m
S=/research/shared/direction-regimes
git sparse-checkout set --no-cone \
  "$S/margin_clock/" "$S/market.py" "$S/sources.csv" \
  "$S/onset_clock/__init__.py" "$S/onset_clock/source.py" \
  "$S/onset_clock/months.json" "$S/onset_clock/settlements.csv" \
  "$S/index_gap/__init__.py" "$S/index_gap/recent.py" \
  "$S/index_gap/review.py" "$S/index_gap/chronology_quick.py" \
  "$S/index_gap/chronology-lock/decisions.csv" "$S/index_gap/chronology-results/*.csv" \
  "$S/index_gap/rank-lock/days.csv" "$S/index_gap/rank-days.csv" \
  "$S/index_gap/rank-market/first.npz" "$S/premium/market/waves.csv.gz"
git checkout --quiet
cd research/shared/direction-regimes
```

用 `git rev-parse HEAD` 记录实际版本。如果该分支继续前进，复查旧版时检出对应的提交。以下命令均在 `research/shared/direction-regimes` 下执行。若已有他人改动，用新目录，不重置其工作树。

## 不装分析依赖即可复算

```bash
python3 -S -m margin_clock.offline
python3 -S -m margin_clock.audit_lead "$(mktemp -d)/lead-check.json"
```

第一条只读，使用 Python 3.12 标准库。先核对本目录与上游文件的 SHA-256，重建 120 天排名和冷却，确认原时点、方向符号、两档逐笔首价、分方向命中和成本，另算[事后上限](LIMIT.md)。这一步以已发布的合格标记、变化量、拟合分数和分钟首笔表为输入，不会下载整套历史或重拟合。第二条可选，从已复核逐条路径重算提前量拆分，输出须为不存在的新文件。它不重取交易记录。

## 独立抽一条公开样本

```bash
python3 -S -m margin_clock.example primary --public
python3 -S -m margin_clock.example recent --public
```

分别重建两个时间窗的第一条 J，和 [主窗记录](examples/primary.json)、[近期记录](examples/recent.json) 对照。每条只需少数公开请求和 curl。脚本核验本次需要的仓位原页摘要、币安分钟月包、逐笔日包及交易所校验文件。从 61 个双边仓位点、61 根已收分钟线重算输入，结合历史排名表、已锁模型和原始成交，查验四个端点、成交号与方向。模型训练不在单条检查中重跑。

将 `--public` 换成 `--cache /path/to/cache` 可使用下一节保留的原始包。公共接口如有修订或限速，先核对错误。单条工具遇限速立即停止，不循环请求。统计页原文或标准化值改变都不能冒充原版复现。

## 全过程重建

需要 Python 3.12、git、Bash、curl、GNU coreutils 和支持 C++17 的 g++。首次运行会从 Binance Public Data 与 Bitfinex 公共统计接口取数据，建议预留 8 GB 本地空间。用已验证的原包缓存重跑可离线完成计算。每次输出用不同的新目录，禁止把缓存或运行日志推入仓库。

```bash
lab=$(mktemp -d)
python3 -m venv "$lab/env"
source "$lab/env/bin/activate"
python3 -m pip install -r margin_clock/requirements.txt
bash margin_clock/replay.sh "$lab/cache" "$lab/run"
```

要同时重绘图片和生成 Excel，在已装 Noto Sans CJK Regular、Bold 的 Debian 环境下执行下式。字体路径见 [figure.py](figure.py)。

```bash
bash margin_clock/replay.sh "$lab/cache" "$lab/rendered" --render
```

[replay.sh](replay.sh) 先验摘要，只复制研究代码、文档、清单和上游固定依赖，**不复制本轮时点、方向、成绩或复核结果**。缓存只存下载原件。每步向新的空目录写入，再与公开清单逐项比较。重取的币安月包包括既有构建流程所需的现货数据，本轮模型没有使用现货特征。旧版已固定的原 P 候选、分钟首笔表、波段等作为输入，未重新下载全部三年逐笔日包。复核重新计算所有日摘要，并对每个有信号的月份两组首条涉及的交易日重新解码。另对有端点标记的交易日做[事后独立检查](exception.json)，只核查数值，不替换输入。无需把约 32 GB 的整批逐笔日包作为本轮重建的前提。

- 复用的官方包放在 `cache/months` 和 `cache/daily`，均含 .CHECKSUM，统计页与补查页分别放在 `cache/bitfinex` 和 `cache/probe`。初次取 548 页至少约 39 分钟，另计行情、补查和计算时间。遇 429 完整采集器遵守服务端冷却时间并至少等待 310 秒。若外部手动中止，须等冷却结束再继续。新开输出目录，保留通过校验的原包。
- 复算基于 CPython 3.12.14、[固定 Python 包](requirements.txt)、g++ 14.2。BLAS 线程数见脚本。不同 CPU、数值库与渲染库可能影响浮点末位和文件摘要。字节不合会中止，不要覆盖原清单。可先运行无依赖复核，再定位首个分歧。用新版本记录上游修订。
- 常规命令不生成工作簿或图。带 `--render` 的脚本还检查所有报告数据单元格、完整发布摘要及离线复算。可使用上面的独立临时目录，避免在源目录生成文件。

## 时间与字段

| 文件 | 核查重点 |
|---|---|
| [仓位页](sources/pages.csv)、[独立重读](position-check/check.json)、[换边界补查](gap-probe/check.json) | 起点含，终点不含。下载、补查分别记录，不回填缺失 |
| [五分钟筛选](calendar/attrition.csv)、[预热](calendar/warmup.csv.gz) | 筛选代码 1 到 9 按左至右排除原因排列，最后为发出。ge 是历史绝对变化不小于当前的数量 |
| [锁定方向](locked/calls.csv)、[训练](locked/training.csv) | d 决定时间，b 最晚可见仓位点，block 测试块起点。UTC 毫秒。net15 为仓位变化乘一亿，score 为两个逻辑模型输出之差乘一亿取整 |
| [送达前更新](updates.csv)、[配额](pairs.csv) | 每个到达预算单独更新。配额只看原分数，保留跳过的时点。XX 自选自判，BB 纯量价自选自判，1X、2X 固定取首位或次位，BX、XB 交叉，XF、XO 在 X 的时点分别用逆一小时与原方向 |
| [逐条](observations/ledger.csv.gz)、[原始抽查](raw/prices.csv) | 价格单位为 0.01 USDT，event 为资金费时间，fee 为未乘方向的资金费基点。方向 +1 多、−1 空，0 为无方向。actual=0 时查 priced 区分缺价和平价 |
| [拆分](lead/breakdown.csv)、[漏报](coverage/waves.csv) | 前者按提醒计次，后者按独立行情计段。分母不能互换。触线时间按分钟 0 秒和 59 秒分别计 |
| [按月结果](results/monthly.csv.gz)、[半量按月](paired/monthly.csv.gz) | 每月、每一侧保留零行。平价、缺价、沉默未对，总体用 n 为分母。按侧仅用该方法给出该方向的行。费用只按有效定价行平均 |

若继续开发，请用新目录和独立清单，保留所有历史失败。任何未公开前瞻和线上系统均非这里的输入。
