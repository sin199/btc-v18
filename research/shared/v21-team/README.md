# V21 第三轮 · 五方向协同

[联合研究报告](report.md) · [中文逐笔表](review.csv) · [验收表](results/verdict.csv) · [预案](plan.md) · [单时点纸面信号](snapshot.md)

**状态**　四个信号和执行模块及独立复核均已运行。每笔净变动、相对等量随机参与的增量、去最佳交易和压力测试未通过，当前只适合研究。没有上线、后台监控或真实订单。历史复算使用离线文件。中文逐笔表较大，GitHub 可能只提供原始文件下载。

## 可重复运行

在仓库根目录使用 Linux、Python 3.12、[已固定的依赖](../../requirements.txt) 及 GNU coreutils。保留断言。复算与单元测试无需 API 密钥、网络或历史分支。脚本使用新目录，避免覆盖归档。

```bash
set -eu
cd research/shared/v21-team
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
o=$(mktemp -d)
sha256sum --quiet -c INPUTS.sha256
sha256sum --quiet -c SHA256SUMS
python3 -W error -m unittest discover
python3 -W error replay.py --output "$o/results"
python3 -W error score.py --results "$o/results"
python3 -W error verify.py --results "$o/results" --output "$o/checks.csv"
python3 -W error review.py --results "$o/results" --output "$o/review.csv"
python3 -W error diagnose.py --results "$o/results" --output "$o/diagnostics"
diff -rq results "$o/results"
diff -rq diagnostics "$o/diagnostics"
cmp checks.csv "$o/checks.csv"
cmp review.csv "$o/review.csv"
```

如需另外重建 2020 至 2021 公开行情，运行 `python3 collect_early.py --cache "$o/cache" --output "$o/inputs"`，需要 curl 和网络。24 份币安永续行情月包、22 份资金费月包逐一核对官方校验值。另核对 3 批公开接口费率。来源见 [sources.csv](inputs/sources.csv)。覆盖的 210,528 根五分钟线与第二轮数据重叠 88,128 根，OHLC、成交量、主动买量逐项一致。仅保存缺少的部分。公开接口日后可能修订，重建时请另存差异。

[market.py](market.py) 将 early.npz 和 [V21 第二轮](../v21-trend/README.md) 的 candles.npz、[W11](../w11-expansion/README.md) 的 earlier.csv.gz 以及仓库最近一年行情分别接成两条连续时间轴。币安首根 2020-01-01，OKX 首根 2024-12-16。提前预热，分段不重置均线。均以 UTC 零点开始。币安 2022 年 5 月前采用 0.01 档，之后为 0.1，OKX 为 0.1。资金费率按 UTC 00、08、16 时核算，入场边界除外，退出边界计入。mark_source 记录实际标记、标记收盘、合约收盘近似或缺失。

## 怎样查一笔记录

- [决策](results/decisions.csv.gz) 按 venue、i 唯一。bn 为币安 BTCUSDT，okx 为 OKX BTC-USDT-SWAP。i 为该场所的五分钟行号，t 为信号收盘 Unix 毫秒，raw_side、side 分别为初始和过滤后方向。+1 多，−1 空，0 观望。gate_reason 和 entry_reason 分别解释资格和首次确认。j 为确认行，confirmed_ms 是确认收盘时间，均可能晚于 t，不能用于更早下单。
- [执行表](results/trades.csv.gz) 再按 model 区分六种规则。[成交分腿](results/legs.csv.gz) 的 j 为退出行，weight 为平仓比例，exit_ms 至 exit_end_ms 是可确定的成交区间。[移损](results/moves.csv.gz) 的 j 为收紧保护价首次生效行。入场价和退出价是计滑点之前的参考值。status 为 fill、skip、missing，放弃计零，缺报价不补。gross 为毛基点，net 扣费用和滑点，funded 再计资金费。数值空白表示缺测或不适用。
- [统计](results/summary.csv) 的 early、history、transfer 分别为币安新增历史、币安复用历史及 OKX，bn_same 是币安与 OKX 同期的子集。basis 为收益口径。grid_bp 只排除未定价时点，trade_bp 按成交数计算。尾部取向上取整的最差 5%，payoff 为平均盈利除以平均亏损绝对值。drawdown 是固定名义金额、已实现累计基点曲线的最大高低差。[组合贡献](results/effects.csv) 只在各路径都有定价的时点拆分，history 因此少 2 个时点。
- [核验](checks.csv) 共 18,816 个时点、112,896 行路径、70,634 行模拟成交、84,311 条分腿、34,637 次止损调整。六种规则使用相同市场时点，不能作为独立样本。另有 30 个截断点逐项核对未来行情不会改变已产生的判断。主检验为预先登记的两个配对区间。其后追加的[确认耗时拆解](diagnostics/latency.csv)和[快照示例](diagnostics/example.json)不改变验收结果。

## 交接

主预案 b344432，输入 4b34600，四个模块及测试 65c9a28，回放和纸面入口 8fac0a3，结果 d8b1435，独立验证与中文逐笔表 7742952，补充拆解 d1c6d07。与共享分支的 W12 分目录共存。继续研究时保留原始时点和零交易基准，记录交易前实际可见的条件，独立检验未来数据。
