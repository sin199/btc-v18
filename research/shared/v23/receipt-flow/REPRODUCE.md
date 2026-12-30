# RF01 可复现资料

基线为 sin199/btc-v18 的 d89180cd7fdab0a7207eddf5de9d1e1049da4652。使用此研究分支完整副本的 research/shared/v23/receipt-flow，保留相邻目录。另取同一仓库的 [fa1e36b 历史公开资料](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes)，以其中 research/shared/direction-regimes 的绝对路径作为 ARC。Python 3.12.14，依赖按 ARC/margin_clock/requirements.txt。只用行情归档。指纹在 market.py。工作目录与两个源码目录分离，目录变量均取绝对路径。

~~~bash
export PYTHONDONTWRITEBYTECODE=1 TZ=UTC OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset PYTHONOPTIMIZE
work=$(mktemp -d)
bars="$work/bars"
out="$work/out"
cache="$work/months"
mkdir "$cache"
(cd "$ARC" && python -m onset_clock.source "$cache" "$bars" && python -m margin_clock.audit_binance "$cache" "$bars" "$work/perp.json")
python audit_spot.py "$cache" "$bars" "$ARC"
for h in BASE CODE LOCK OUTCOME REVIEW; do sha256sum --quiet -c "$h.sha256" || exit 1; done
python test_replay.py
python upstream.py "$bars" "$out"
python filter_signals.py "$bars" "$ARC" "$out"
python settle.py "$bars" "$ARC" "$out"
diff -qr results "$out"
python parity.py "$bars" "$out"
python refit.py "$bars" "$ARC" "$out"
python recheck.py "$bars" "$ARC" "$out"
~~~

本轮已缓存月包和公开首笔档案。重验永续、标记价格、费率等 181 包及所需现货 37 包，未重新下载逐笔全集。[永续核查](perp-audit.json) 的 239 分钟笔数异常中 149 分钟开价也不同。按数据规则弃用对应首笔并将异常首触路径记未知。[现货核查](spot-audit.json) 从 2023-11 起全量验证 1,621,440 根，包含 2025 年起微秒转换。

时间字段为 UTC 毫秒，t 是五分钟收盘，lag 是相对 t 的分钟数。entry、exit 单位为美分，entry_ms、exit_ms 是各自相对分钟边界的偏移。side 正一为多，负一为空，汇总零为全部。first 为相对送达分钟，−1 超时，−2 无法核验。touch 为零还包括同分钟双触。资金费正数表示支付。A 是满足 G2、C1 精选与全局间隔的研究对照，未复制原条件交易单。权重只适用于所属历史季度，分数没有概率解释。

每块先拟合基线，低一层模型按 9 个月训练、3 个月定阈、下 3 个月检验前推。只在历史块完全结束后复用已成熟标签。上游训练在边界前一小时截断，空档后重新积累 289 根连续数据。逐侧 P 的输入是强度比、60 个单分简单收益基点的平方和开根、按方向对齐的 5/60 分钟及首分钟收益基点。F 依次追加过去 5 分钟、首分钟两段的现货和永续净主动买比例、永续减现货的简单收益差基点，均乘方向。S 只有强度。F、P 是经标准化的 L2 逻辑回归原始分，保存时还原到原单位。所有去留在统一读取结算表之前提交。
