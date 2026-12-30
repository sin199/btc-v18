# OF01 的复算方法

[研究结论](README.md) · [预案](PLAN.md) · [独立抽查范围](CHECK_PLAN.md) · [改向上限](BOUND_PLAN.md) · [成交年龄和概率诊断](INFORMATION.md)

研究分支 `research/option-flow-38e0692`，从 [QF01 最终提交](https://github.com/sin199/btc-v18/commit/38e069232adeacfced6ef8175b6de4fdcd76a0cc) 继续。仅在 `research/shared/direction-regimes/option_flow` 新增内容。没有合并其他日历、修改旧预测、调整线上服务或操作交易账户。

## 最短路径

在空目录执行。复核账本只需 Git、Python 3.11 或以上。已有完整分支副本时，进入 `research/shared/direction-regimes` 运行最后一行。脚本故意不依赖操作系统的 site-packages。

~~~bash
git clone --depth=1 --single-branch --filter=blob:none --no-checkout \
  --branch research/option-flow-38e0692 https://github.com/sin199/btc-v18.git btc-of01
cd btc-of01
p=research/shared/direction-regimes
git sparse-checkout set --no-cone \
  "/$p/option_flow/" "/$p/quarter_flow/" "/$p/market.py" "/$p/sources.csv" \
  "/$p/onset_clock/" "/$p/margin_clock/" "/$p/usd_spot/" "/$p/receipt_path/" \
  "/$p/index_gap/rank-market/first.npz" "/$p/index_gap/rank-days.csv" \
  "/$p/index_gap/rank-lock/days.csv" "/$p/index_gap/rank-lock/decisions.csv.gz" \
  "/$p/index_gap/chronology-lock/decisions.csv" "/$p/premium/market/waves.csv.gz"
git checkout
cd "$p"
python -S -m option_flow.portable
~~~

`errors` 为零表示发布的逐条方向、市场路径、费用、分组汇总、漏报、改向次数、整数上限、概率质量与门槛判定相互一致。该步骤不下载行情、训练模型或重抽月份。文件指纹校验用于发现变动，不能证明交易所的历史接口完整无缺。

## 离线重建与外部数据校验

Linux、Python 3.12、[原依赖清单](../margin_clock/requirements.txt)。建议用全新虚拟环境，输出和缓存放在仓库外。重放命令只读检查目录，输出目录必须尚不存在。随机数种子、单线程 BLAS、UTC 和 gzip 时间元数据已固定。使用不同的库或解压器版本，浮点数末位或压缩字节可能变化，遇到错误请保留首次差异。

~~~bash
work=$(mktemp -d)
python3.12 -m venv "$work/env"
source "$work/env/bin/activate"
python -m pip install -r margin_clock/requirements.txt
bash option_flow/replay.sh "$work/offline"
~~~

此档从库内的 37,380 行观察窗分钟聚合重新得到全部模型、预测和得分，复跑独立求解器与整月重抽。原始日历、已到期标签和逐笔边界来自 QF01。若需重新从 Deribit 核对聚合输入，在上面命令后另用新目录执行下列命令，需 curl。每个排序方向限两个并发请求，统一限速，可复用已验证的本地页。相同原始响应在缓存中只写一次，重复执行可续取。

~~~bash
bash option_flow/replay.sh "$work/events" "$work/public"
~~~

若要重读币安原始行情，先按 [QF01 重建方法](../quarter_flow/REPRODUCE.md) 取得币安月包目录、分钟数据目录、两类季度合约特征目录及边界逐笔缓存。需要 g++、unzip、足够的下载量及临时空间。全量重建会读取大量公开历史档案，已有已校验缓存可直接使用。以下变量分别指向 QF01 的 `CACHE` 和 `NEW_OUTPUT`。

~~~bash
bash option_flow/replay.sh "$work/full" "$work/public" \
  "$QF_CACHE/months" "$QF_OUTPUT/bars" "$QF_OUTPUT/flow" "$QF_CACHE/tape"
~~~

完整模式验证原始 BTCUSDT 成交、历史预测、全量资金费，再按月首条 P 从币安重取抽查日并独立核对。要强制重新取样，使用新的 `PUBLIC_CACHE` 目录。所有模式均不使用账户或 API 密钥。要重建静态展示，可单独执行以下命令。图依赖 Linux 的 Noto Sans CJK 字体。

~~~bash
python -m option_flow.workbook "$work/OF01.xlsx"
python -m option_flow.audit_book "$work/OF01.xlsx" "$work/book-check.json"
python -m option_flow.figure "$work/OF01.png"
~~~

## 数据口径

时间一律为 UTC 毫秒，查询日志 `usIn`、`usOut` 为服务器处理此次**历史查询**的微秒时间，不能拿来估计当初的数据发布时间。币安首价及末价单位为美分，即数值除以 100 为 USDT。期权量用百万分之一 BTC 存储，期权价格和指数价按 1e8 存储。

- [期权原始公开方法](https://history.deribit.com/api/v2/public/get_last_trades_by_currency_and_time) 使用 `currency=BTC`、`kind=option`、`sorting=asc` 或 `desc`、`count=1000`。内部左闭右开区间 [a,b) 对应 `start_timestamp=a`、`end_timestamp=b−1`。遇到满页或 `has_more` 则按时间再分段读取。反向边界两端各扩一秒，裁回原窗后复算。两种排序都依赖同一家交易所。交易所未来可能更改保留期，重取缺档不能解释为历史零成交。
- [窗口指纹](source/windows.csv) 计算前按时间和数字成交号升序排序。每笔用竖线连接时间、成交号、合约名、主动方向、数量整数、指数整数、权利金价格整数和特殊成交掩码，行末一个 LF，ASCII 编码。掩码从最低位依次是 combo_id、combo_trade_id、block_trade_id、block_trade_leg_count、block_rfq_id、liquidation，非空则置位。仅这些经济字段参与规范化 SHA-256，完整响应与单笔成交号不发布。
- [观察窗聚合](source/minutes.csv.gz) 的键为 h 和 start。同一 UTC 分钟被相邻提醒取用时可以出现两次。每行包含首末成交时间与指数、总笔数、按特殊类型→期限→行权价顺序互斥剔除的笔数、合格看涨和看跌两组各自的笔数、净量和权重平方和。[去重证据](coverage/unique.json)仅按唯一 UTC 分钟计，另有成交号去重验证。
- [原永续成交日目录](../index_gap/rank-lock/days.csv)和[资金费结算记录](../onset_clock/settlements.csv)来自币安公开档案。24 个日包重读记录见 [binance/days.csv](binance/days.csv)。多空资金费符号相反。若方向为 s、首末价分别为 x 和 y，净基点为 `s × (10000 × (y−x)/x − 资金费基点) − 每端成本 × (1+y/x)`。历史成交首价只代表公开报价路径，无法复原个人成交。
- [锁定名单](lock/predictions.csv)以 clock 和 d 为唯一键。up 和 down 开头字段按 1e8 存储，z 为两者未取整前的差再按 1e8 取整。先用成熟的两档标签各自拟合二元头，一致向上或向下以外的情况均为两个零。预测的两个概率不互补。
- [路径](results/paths.csv.gz)以 clock、d、minutes 为键。side 是首触，actual 是末价，正一为向上，负一为向下，零在首触表示未触线、在末价表示平价。ready 要求送达前没有触线且收到至少五分钟后才首次触线。第 2、5 分钟档以实际首笔校准边界，第 7、10 分钟档使用分钟口径。
- [波段统计](results/waves.csv)将漏报分解为反向与沉默。波段以触线时刻归属窗口。靠近窗口起点一个完整提前区间、以及靠近窗口终点无法获得完整决策观察期的事件保留在分母，另列 start_edge 和 end_edge，不据此提高召回率。P 和 Q 的交叉时点只在训练中去重，比较时保持各自的完整日历。
- [配对统计](results/paired.csv)的全量行保留沉默的对照，子集行按 Agree 与所有对照共同选时。最强对照由当次样本的同组首触正确数决定。[区间](results/intervals.csv)不对历史方向筛选、市场制度变化或其他研究的反复挖掘作保证。

## 独立复算追加检查

下列步骤复现看到主成绩后的分层检查，通过 SciPy 和另一种循环实现复核。与主检验分开执行。若已运行带公开数据缓存的重放，也可运行最后一组命令重建期权末笔年龄核查。

~~~bash
python -m option_flow.subset "$work/subset"
diff -qr "$work/subset" option_flow/subset
python -m option_flow.audit_subset "$work/subset-check.json"
cmp "$work/subset-check.json" option_flow/subset-check.json
~~~

~~~bash
python -m option_flow.audit_sources "$work/public/deribit" "$work/ages.json"
cmp "$work/ages.json" option_flow/audit/ages.json
~~~

## 远端证据链

本轮以 [38e0692](https://github.com/sin199/btc-v18/commit/38e069232adeacfced6ef8175b6de4fdcd76a0cc) 为父提交，按下列顺序向独立分支快进推送并核对。未改为正式规则。复算程序及结果数字有关的提交均在这里，后续报告编辑不影响方向和标签。

| GitHub 提交 | 研究阶段 |
|---|---|
| [edad522](https://github.com/sin199/btc-v18/commit/edad5223c41642707ddc383e3a96fab66550a74f) | 预先固定期权成交、原时点配对、首触方向和送达核验 |
| [9416813](https://github.com/sin199/btc-v18/commit/9416813da110b282b5f599fab15bb90f030634a9) | 实现匿名双序提取并固定原始成交复查范围 |
| [e3f3eb6](https://github.com/sin199/btc-v18/commit/e3f3eb68e2031bb2d6167729213e939f819013a5) | 新增期权逐分钟聚合、独立降序校验与币安公开日包验证 |
| [0a77f61](https://github.com/sin199/btc-v18/commit/0a77f61351d2761a7f861999bc10d3c24e4cf3e1) | 固定双向独立训练、时间隔离、陈旧输入与未来污染测试 |
| [4d9d023](https://github.com/sin199/btc-v18/commit/4d9d02314592d7eedbeffdc83250e8f862bde848) | 预设固定条数的两档方向上限并用穷举校验 |
| [8dc876f](https://github.com/sin199/btc-v18/commit/8dc876f34b773d932eb9d6fe1bab66862ec3d883) | 实查24个币安公开日包并复现旧时点、逐笔边界和资金费 |
| [fa9e900](https://github.com/sin199/btc-v18/commit/fa9e900f24e81c85100acb22f17662ff3460bfa7) | 冻结首触、时间损耗、漏报、费后净值和按月配对计分 |
| [4220c50](https://github.com/sin199/btc-v18/commit/4220c504b5d8b6bad390e4a6bb7ff7025bee8f79) | 固定跨窗口去重、末笔时效检查及另一套拟合与行情复算 |
| [6e8360c](https://github.com/sin199/btc-v18/commit/6e8360c5905b99efabb68171c5768e74fd227790) | 发布正序聚合、去重计数和时效分布，待反向逐窗复核 |
| [8a19bfa](https://github.com/sin199/btc-v18/commit/8a19bfa6dba6469340ef85b88bcbf38b117baa35) | 新增独立账本复算、概率检验和两档方向上限的动态规划交叉验证 |
| [a023129](https://github.com/sin199/btc-v18/commit/a023129c3f02bd838bc75c3d611a19638600dc09) | 提供三档复算命令、中文逐条表生成器和逐格验算 |
| [b5184c9](https://github.com/sin199/btc-v18/commit/b5184c96a9013fd71d6b94908523504804967cdd) | 增加分页树、跨窗成交去重与末笔年龄的反向校验 |
| [56cb6ee](https://github.com/sin199/btc-v18/commit/56cb6ee1e3547b9f5df1c770a0e89cd5963cc3a1) | 核对1246个独立时点与37380行分钟聚合，双向重读差异为零 |
| [62f2bde](https://github.com/sin199/btc-v18/commit/62f2bdeb0c3e91424dcd01a678a6f47a0dc3b8cb) | 锁定三段24个二元拟合及921条原时点新旧方向，尚未计分 |
| [c588f7b](https://github.com/sin199/btc-v18/commit/c588f7b93bd60f95dcb4434b169b06a83839a8b2) | 完整历史结果未通过，保留同刻对照、两档首触、低频子集和费用 |
| [418f822](https://github.com/sin199/btc-v18/commit/418f8228fefd534697a0eaf9b61064a9fd36c683) | 独立复核方向、全路径、真实资金费和低频上限，附中文核对表 |
| [a9fc0ad](https://github.com/sin199/btc-v18/commit/a9fc0adf8743d644679dcf2e032c0f3f35ef4ca3) | 登记成绩公开后的低频解释检查，保持所有旧方向与门槛不变 |
| [3790469](https://github.com/sin199/btc-v18/commit/3790469b5b72b7e3e80f232247f97883aed00c07) | 对已公布低频组按月和方向作同数量抽样与循环平移核查 |
| [36d2e64](https://github.com/sin199/btc-v18/commit/36d2e649586b0cf73a031a446f982ae6acb08731) | 保留32项配对结果及72个逐月剔除检查，筛选证据不足 |
| [8a002e0](https://github.com/sin199/btc-v18/commit/8a002e09f73c5b69243d4292528394a2a768141a) | 独立复算32项条件比较及72项逐月检查，最大数值差低于1.1e-14 |
