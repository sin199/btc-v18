# LC01 复现与独立核查

使用 sin199/btc-v18 的 research/v23-lead-clock-3309fb2 研究分支。起点为 [3309fb2](https://github.com/sin199/btc-v18/commit/3309fb29416487a429b84d3d6982367a103ceeb7)。只在 research/shared/v23/lead-clock 新建文件。原 RF01/02 的历史结论、候选和归档都未修改。

## 资料

- 另取同仓库 [fa1e36b](https://github.com/sin199/btc-v18/tree/fa1e36b2ff597fe00c05f757fe5a560e6c8a125d/research/shared/direction-regimes)，将其 research/shared/direction-regimes 的绝对路径赋给 ARC。需 sources.csv、market.py、onset_clock、margin_clock、index_gap/rank-days.csv、index_gap/rank-market/first.npz、premium/market/waves.csv.gz。依赖用 ARC/margin_clock/requirements.txt。实测 Python 3.12.14，时区数据库需含 America/New_York。
- 在本分支保留相邻 receipt-flow 目录。由候选表取 T、原方向、C1 强度、时间块和同刻对照。不得将上一轮读到 T 后才知道的 ready 或筛选标签回填。本轮用已有币安公开归档和校验文件重读 181 包，逐列核对 2,629,440 个永续分钟、3,288 个资金费时刻，核对已有 1,096 天首笔摘要和 1,578,240 分钟首笔表。没有重新下载全量逐笔。239 分钟笔数有差异，其中 149 分钟开价也不同。涉及异常的首笔与路径按规则标记。[核对统计](input.json)
- 无缓存时，以下第一段通过原公开行情程序生成 BARS。若已有对应版本，可直接设置 BARS 为包含 perp.npy 和 settlements.csv 的绝对路径，从第二段离线开始。工作目录为本分支的 research/shared/v23/lead-clock。

~~~bash
set -eu
work=$(mktemp -d)
BARS="$work/bars"
(cd "$ARC" && python -B -m onset_clock.source "$work/months" "$BARS" && python -B -m margin_clock.audit_binance "$work/months" "$BARS" "$work/input.json")
diff input.json "$work/input.json"
~~~

~~~bash
dest=$(mktemp -d)
bash replay.sh "$BARS" "$ARC" "$dest/replay"
python -B workbook.py "$dest/V23-LC01.xlsx"
~~~

## 复算范围

- [模型](fit.py) 使用 T 前完整的 241 分钟，5/15/60/240 分钟的简单涨跌、最高最低宽度、分钟收益平方和开根、主动买量占比的两倍减一和笔数。收益及宽度单位为 bp。加入 5 对 60、15 对 240 的宽度比，分母不低于 1 bp。L 另加 UTC 和纽约日内分钟数、纽约周一至周五标志、小时内分钟数与 UTC 八小时周期内分钟数。列舍入六位。从 2023 年 12 月起每三个月为一块，块号 0 至 11。第一条训练时点缺前一分钟的首笔记录，对应目标记零。
- [训练表](out/fit.csv) 中首末时刻为 UTC 毫秒。每个获评块有 9 个月训练、紧接 3 个月定阈。按截止时间筛选，旧检验块完全结束后才可在后续轮次复用。模型重新学习多空各自的双档严格目标，只有原侧分数过门槛才保留。相邻训练标签会重叠，不将训练时点视为独立样本。
- [计分](evaluate.py) 中 lag 为 T 至模拟送达的分钟数，entry、exit 是 USDT 美分，entry_ms、exit_ms 是相对各自目标分钟的首笔偏移。first 为首触所在分钟序号，−1 超时，−2 路径无效。首触在 0–29 分钟定位，窗口末端不额外取下一分钟内零散毫秒。20 bp 含等号。同分钟双触记未知。第 5 分钟先触时，若首笔偏移不早于送达首笔偏移，则已满 300 秒。反之若首笔已过线则过早，否则未知。严格下界不计未知。upper 仅放宽这一种边界。资金费按实际两笔的时间左开右闭计算。
- [独立训练](check_fit.py) 不调用主训练程序。32 个模型、48 个阈值、4,042 个时点的三组分数和去留全同。[结果](checks/refit.json)。[独立路径](check_paths.py) 用整数和十进制定价，逐笔核对 8,084 条路径及 24 行汇总，含 281 条第 5 分钟首触和 506 次资金费跨越，按波段反查漏报。[结果](checks/audit.json)。[独立区间](attribution.py) 明确列出重抽的日期，复核全部 12 项主区间。没有重新拟合上游 G2/C1。
- 从 GitHub 在 [3386908](https://github.com/sin199/btc-v18/commit/33869085a37b056d41a69a9822d8a25339852f4d) 重新克隆，仅取本目录和相邻 receipt-flow，使用同一份已验行情。六个边界测试通过，重训、决策、逐笔与统计、独立复核、补充分解均通过逐文件比较。中文表格另用 openpyxl 重读四张表的行数和去留、联合成功计数。
