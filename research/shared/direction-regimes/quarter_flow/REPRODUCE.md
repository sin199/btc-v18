# 复现 QF01 与接手说明

[研究结论](README.md) · [证据与局限](EVIDENCE.md) · [原规则](PLAN.md)

本目录对应独立研究分支 `research/quarter-flow-b093d82`。起点是[上一轮美元现货及其复算](https://github.com/sin199/btc-v18/commit/b093d8261aea06e16cd5ef9c04aeb3508a5a250b)。当前目录是唯一新增范围。原命中门槛、失败状态、初次读取失败、已锁定的时间和方向均原样保留。

## 快速验算

下列命令仅取本项及依赖。已有该分支完整副本时，直接从 `research/shared/direction-regimes` 执行最后一行即可。Python 3.11 或以上，无第三方包。这个检查用已发布的账本和逐笔边界记录，没有重新下载市场数据。

~~~bash
git clone --depth 1 --filter=blob:none --no-checkout --single-branch \
  --branch research/quarter-flow-b093d82 https://github.com/sin199/btc-v18.git btc-qf01
cd btc-qf01
p=research/shared/direction-regimes
git sparse-checkout set --no-cone \
  "/$p/quarter_flow/" "/$p/market.py" "/$p/sources.csv" "/$p/onset_clock/" \
  "/$p/margin_clock/" "/$p/usd_spot/" "/$p/receipt_path/" \
  "/$p/index_gap/rank-market/first.npz" "/$p/index_gap/rank-days.csv" \
  "/$p/index_gap/rank-lock/days.csv" "/$p/index_gap/rank-lock/decisions.csv.gz" \
  "/$p/index_gap/chronology-lock/decisions.csv" "/$p/premium/market/waves.csv.gz"
git checkout
cd "$p"
python3 -S -m quarter_flow.portable
~~~

它逐项验证目录内各阶段的 SHA-256 清单，独立计算 888 个时点 × 2 个送达档的方向、严格提前、参考价格时间、跨越资金费、模拟成本、同向覆盖及数据滞后。它同时用整数核对 24 个保留上界的可行组合和上界证明。[预期输出](audit/portable.json)的 `errors` 为 0，`passed` 为 false。前者表示核查无差异，后者表示候选未达到要求。

## 完整复算

实测环境为 Linux x86-64、Python 3.12.14、[固定依赖](../margin_clock/requirements.txt)。需要 Git、curl、unzip、GNU coreutils、diff、支持 C++17 的 g++。执行第二个脚本生成中文静态图时另需 Noto Sans CJK 常规及粗体 TTC 字体，路径见 [chart.py](chart.py)。推荐从仓库外的空目录建立缓存。首次下载约 8 GB 公开压缩资料，要为解压和并发读取预留额外空间。没有交易所登录或 API 密钥需要提供。

~~~bash
work=$(mktemp -d)
python3.12 -m venv "$work/env"
source "$work/env/bin/activate"
python -m pip install -r margin_clock/requirements.txt
bash quarter_flow/replay.sh "$work/cache" "$work/core"
bash quarter_flow/supplement.sh "$work/core" "$work/additional"
~~~

- [replay.sh](replay.sh) 依次核对阶段摘要、单测、历史永续行情与资金费、季度合约、特征、预测、首价路径、费用、配对、逐笔精度、输入新鲜度、来源差异和筛选上限。各阶段与已发表文件逐字节比较，先匹配方向和时间，再计分。下游读取冻结文件，以避免错用本地更改。
- [supplement.sh](supplement.sh) 在核心复算完成后核验低频分组、每一侧的历史参照、对应误差、月度区间、静态图及工作簿。工作簿覆盖原 888 个时点和两档延迟。低频分组是之后追加的独立 [CSV 明细](selective/lock/calls.csv)，用 UTC 毫秒 `d` 对应原始 [calls.csv](lock/calls.csv) 中 `clock=Q` 的行。
- 输出目录每次必须是新路径。重复运行时保留缓存，把 `core` 和 `additional` 换成新路径即可。核心缓存的 `months` 和 `quarters` 存放月包和校验，`tape` 和 `qtt` 存放双读后核验的永续逐笔片段与季度逐笔分钟汇总。全新缓存会重新下载并双读。使用已有缓存会验证摘要后复用，不能称作重新抓取所有原始逐笔。
- 历史交易所归档变更、文件缺失、优化器版本、浮点环境、字体或图像库不同均可能使逐字节比较停止。保留原清单和失败信息，查明差异后单独登记新版本。不要用发现模式覆盖现有来源，不能把缺档当作零成交。
- 训练与判向只需要时点前的输入。独立核对先根据归档重建输入，再复算训练、筛选和评分。脚本均为离线批处理或只读公开市场资料的下载程序。没有定时器、推送账户或部署步骤。

## 核查路径

| 目的 | 文件 |
|---|---|
| 对齐两种交割数量、精确取整、同一到期日 | [原始读取](source.py) · [第二读取器](audit_source.py) · [可用率](inputs/availability.csv) |
| 全部筛选、隔离和模型 | [预测](predict.py) · [独立拟合](audit_predict.py) · [复算摘要](audit/forecast-audit.json) |
| 合约日包、首价顺序和异常分钟 | [原始记录](source/days.csv) · [核对结果](audit/audit-precise.json) · [精度复算](audit_precise.py) |
| 重建 15,897 个波段及费用 | [行情验证](audit_market.py) · [独立计分](audit_grade.py) · [事件验证](audit_events.py) |
| 先匹配过去时点再核对是否启动 | [配对说明](MATCH.md) · [审计](audit_pairs.py) |
| 改动输入截止与成交档版本 | [时效](audit_lag.py) · [成交重建](recover.py) · [异常记录](READER_NOTE.md) · [逐笔复算](audit_versions.py) |
| 上限证明、低频筛选 | [证明](limits/proof.json) · [独立计数](portable.py) · [低频复算](audit_focus.py) |
| 工作簿和静态图 | [原始展示数据](evidence.py) · [工作簿复核](audit_book.py) · [核查摘要](audit/book-review.json) |

## 分阶段留痕

| 阶段 | 固定提交 |
|---|---|
| 预案、数据、原始方向 | [023ab86](https://github.com/sin199/btc-v18/commit/023ab86490dc6ace276ed30f600a84fdb40f0f5d) · [492d01d](https://github.com/sin199/btc-v18/commit/492d01da52f40417b77dc5107f1aa3a9df41993c) · [d88ebbf](https://github.com/sin199/btc-v18/commit/d88ebbfefea5eb88a0e73eb75eb78065b079fe93) |
| 计分实现、原失败、逐笔修正及复核 | [0191375](https://github.com/sin199/btc-v18/commit/0191375a6a9bb53c7fb6eb8f5762d8750d24fe2d) · [a3653f7](https://github.com/sin199/btc-v18/commit/a3653f79237592670741ec6af0577c39c8e58227) · [5976731](https://github.com/sin199/btc-v18/commit/5976731f2a3bde21d1a217784f1ca917f089e28d) · [02c513a](https://github.com/sin199/btc-v18/commit/02c513aa95dd37d07d29ce188653c1348d150483) |
| 季度逐笔差异及独立复核 | [39a779b](https://github.com/sin199/btc-v18/commit/39a779b4fdec0ec6682ce4335439721dfe094deb) · [fe3351c](https://github.com/sin199/btc-v18/commit/fe3351c5f9f56f7973cb686f49bff8c2a1348ca0) |
| 保留上限与标准库验证 | [d690f8e](https://github.com/sin199/btc-v18/commit/d690f8e4048d1706273786af2606134059cff4bb) · [442500c](https://github.com/sin199/btc-v18/commit/442500cf7848e5ed3343cdf0bd72fab6fcc034d5) |
| 低频补充预案、名单、结果、独立验证 | [f3e606a](https://github.com/sin199/btc-v18/commit/f3e606a9b99b572c4d0831fd988558ce3e32fe4c) · [dd2b996](https://github.com/sin199/btc-v18/commit/dd2b996bfd9b4c0b0e2e454f4cd481e17d5ee5e7) · [1638122](https://github.com/sin199/btc-v18/commit/1638122459d8e0932da8907d9e8d4a4ca2aac195) · [1acb0c5](https://github.com/sin199/btc-v18/commit/1acb0c501bee6cae0a689df7f0c394b9f5e683f7) |

## 给下一个研究窗口

这条季度净量路线没有达到方向目标。保留历史时点作为可对齐的负对照。若继续，优先用有独立发布时间和市场含义的新输入，在新目录记录不同的判向假设，再与同刻 Base 逐条比较。先报告两档首触分母、方向改对和改错数、成本、未触线和波段漏报。若能取得真实事件产生时间与接收时间，分开检验“数据尚未到达”和“该合约没有新成交”。当前只有交易时间，不能从历史数据推断实际通知延迟。不要把本轮低频组单独升级，或用反复修改分位数的办法当作一次独立验证。
