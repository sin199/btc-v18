# V21 第四轮复核与接手

[中文结论和示例图](report.md) · [逐笔对照](review.csv) · [事前方案](plan.md) · [数据与异常记录](data.md) · [纸面时钟](clock4.md) · [事后分解](attribution.md)

主候选未通过预定检验。研究仅使用仓库内的历史数据，无需账号或交易接口。复用第三轮状态、方向、确认、平半退出和账本。复用文件与第三轮校验表均固定在 [INPUTS.sha256](INPUTS.sha256)，启动回放时再验证第三轮数据。输入和输出均与其他窗口分开。

## 离线重跑

在本目录运行。实测 Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、GNU sha256sum。保留断言。重跑输出写入新目录，最后核对十份回放与评分文件、中文表、核验表和附加归因。

```bash
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c INPUTS.sha256
set -eu
out=$(mktemp -d)
echo "$out"
python3 -B -W error -m unittest discover
python3 -B -W error replay4.py --output "$out/results"
python3 -B -W error score4.py --output "$out/results"
python3 -B -W error verify4.py --results "$out/results" --output "$out/checks.csv"
python3 -B -W error review4.py --results "$out/results" --output "$out/review.csv"
python3 -B -W error attribute4.py --results "$out/results" --output "$out/attribution.csv"
diff -rq results "$out/results"
for f in review.csv checks.csv attribution.csv; do cmp "$f" "$out/$f"; done
echo "Reproduction OK"
```

可选图表使用 Matplotlib 3.10.8 和 Noto Sans CJK JP。图形渲染可能随字体或软件版本有差异。

```bash
MPLCONFIGDIR="$out/mpl" python3 -B -W error examples4.py --results "$out/results" --output "$out/examples.png"
```

仅需重新取数时才运行以下命令。公开接口可能修订历史数据，保留原输入。将新文件与仓库归档比对，若不一致需先核实来源。

```bash
python3 -B -W error collect4.py --cache "$out/cache" --output "$out/inputs"
diff -rq inputs "$out/inputs"
```

## 如何查一笔

- [决策](results/decisions.csv.gz)中 side 为第三轮资格方向，selected 为本轮入选方向，取值 1 多、−1 空、0 放弃。j、entry_reason、confirmed_ms 是旧确认对照，主规则不读取。t 是 UTC 信号收盘毫秒时间戳。
- [账本](results/trades.csv.gz)按 venue、t、model 唯一定位。side 为各模型实际候选方向，gate_side 为原资格。i、start 和 [平仓腿](results/legs.csv.gz)、[止损更新](results/moves.csv.gz)中的 j 只在所属行情序列有效。fresh 使用独立预热序列，不能只按 i 关联。移动表 j 对应生效的开盘行。盘中触价只给时间范围。
- 对 Early、GateRun、Delay、Late，target 是达到 2R 的收盘门槛。对 Team、Half，它是 1R 平半价。net 扣费滑，funded 再计资金费，stress 提高费用但保持原保护规则。skip 表示放弃，在每时点统计中记零。missing 表示价格不可核算。资金费缺失保留空值，复盘表标为未知。
- [汇总](results/summary.csv)使用 basis 指定的净收益口径。trade_bp 的分母为可计算成交数，grid_bp 包含观望时点。bn_same 是后期币安子集，仅用于与 OKX 同期对照。对照抽取比例见 [strata.csv](results/strata.csv)，等待与各组配对差见 [effects.csv](results/effects.csv)。
- 图中两例均取新增段对应路径的首笔。[附加分解](attribution.csv)按真实成交比例重算平半及最后一腿整仓价值。表中 sizing_bp、trigger_change_bp 是组内每笔差，contribution_bp 的分母为该期全部 Early 成交数。

## 复核记录

[checks.csv](checks.csv)覆盖 19,542 个决策时点、156,336 条规则记录、33,370 笔模拟成交、38,667 条平仓腿、22,844 次止损更新。33,370 包含对同一时点的不同模拟，主规则实际为 1,967 笔。原有 18,816 个时点和 Team 账本逐列与第三轮一致。预热异常用分钟数据替换后，726 个评分时点的决策记录完全一致。

[筛选核验](crosscheck4.py)独立聚合并以整数分比较价格，逐时点截断，复用第三轮指标与确认检查。另抽 45 个时点从头重算指标前缀、9 个纸面时钟边界检查。 [退出核验](paths4.py)用滞后一根的累计最优收盘重建有效止损，并核查第三轮分腿。 [总核验](verify4.py)按腿展开成本、按结算边界核对资金费，按每日抽中次数重算两项配对区间。旧费率缺标记价时仍用收盘估算，不能视作真实交易所结算金额。
