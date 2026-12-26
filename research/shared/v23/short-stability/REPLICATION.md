# V23 反转输入稳定性复算

工作目录为本分支的 `research/shared/v23/short-stability`，保留同一提交的上游目录。环境使用 Python 3.12.14、NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、scikit-learn 1.8.0、GNU sha256sum。保留断言和单线程数值库设置。执行目录位于本分支即可，不需要行情账户。

## 离线流程

按顺序将每一步输出写入新目录并逐文件比较。下一步总是读取分支里的已校验文件。若比较有差异，立即停止，核查依赖及输入版本。更换依赖可能改变浮点数末位或压缩输出。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1
for f in *.sha256; do sha256sum --quiet -c "$f"; done
d=$(mktemp -d)
echo "$d"
python -B test_policy.py
for phase in develop:development freeze_policy:locked rolling_price:rolling receipt:results grade_bars:bars roll_receipt:supplemental review_policy:policy_checked.csv review_receipt:execution_checked.csv review_bars:bars_checked.csv latency:latency.csv; do
  py=${phase%:*}
  out=${phase#*:}
  python -B "$py.py" "$d/$out" > "$d/$py.log"
  diff -rq "$out" "$d/$out"
  echo "OK $out"
done
```

四项边界测试覆盖半段样本不足或误差打平、到期前不可查询行情、门槛只依赖此前 90 天且当天只取首次达标、历史有效天数不足时不发。日志位于上面打印的临时目录。

如需复绘月度图，使用 Matplotlib 3.10.8 和 Noto Sans CJK 常规及粗体字体，执行下列命令。

```bash
python -B calendar_plot.py "$d/calendar.png"
diff -q calendar.png "$d/calendar.png"
```

## 时序及对照

* 起点 680a492。[预案](PLAN.md) fc28aac 早于三折开发结果 b9f4222。[主规则](RULE.md) de3ca30，清单 40ab18b。[补充预案](ADAPT.md) 03c3910 在主清单冻结后根据数量上界提出，补充清单 2c71b81。主核价结果 3a652c7，分钟结果 c8579a0，补充核价结果 bb32aec。单独的事后送达配对和独立复算 dec22a7。[运行记录](BUILD.md)列出开发时拦截的错误。
* [行情及上游复算](../frequency20/REPRODUCE.md)与[持仓量及账户比来源](../oi-selection/data/sources.csv)保留证据链。币安 BTCUSDT U 本位永续和 OKX BTC-USDT-SWAP 各自使用本所量价。两者均要求币安外部字段在 T−5、T−10 分钟起算的历史窗口内齐全，数值不用于预测。此条件限制了跨所独立性，离线只能确认历史时间戳，无法保证当时实际发布和到达时间。
* 原型在五分钟收盘 T 检查单侧越过此前一小时边界、收盘严格回到区间、相对 T−65 分钟收盘向外达到 20 bp。上破看空，下破看多，形态先冷却至少 30 分钟再检查外部字段。过去及当前价格有效性检查独立于未来，未来标签只用于到期后的拟合、更新和计分。保留历史段尾一小时隔离、上游已知异常及日期空档。UTC 五分钟开盘日计入研究日，午夜收盘归前日。year 是历史段代号，2023 表示含 2024 春季的窗口，1222 代表 2026 年 12 月 16 至 22 日。side 的 1、−1、0 依次为多、空、合计。
* [开发](development/cells.csv)按 180、270、360 个研究日扩展拟合，每折留 90 日预热，再验证 90 日。主训练用从 2022-09-18 起 360 天和从 2023-09-18 起前 180 天。余下 180 天中最后 90 天提供初始门槛和已成熟误差。春季另用前 450 天训练、90 天预热，结果与主段分开。春季和开发都复用旧研究历史。
* 每所每侧分别拟合方向和持续两个逻辑回归，等权分数仅排序。方向为 T 后第二分钟整点开盘到第 15 根收盘严格同向，持续还需前 30 根中至少 16 根同向。每日取同一模型此前 90 个已完成研究日内每天最高分的第 33 高，不足 33 日静默。只取当天每侧首次过线。[主清单](locked/frozen.csv.gz)的 m0 是原量价，m1 至 m15 是各子集，mask 是当期允许输入的位掩码。gate 按 [更新记录](locked/updates.csv)选用对应子集，每 30 天只重算一次开关。过去两个 45 天窗口均须有至少 100 条成熟可判候选，且单项加入后分别降低方向 Brier 平方误差。每个半段的 mature_ms 均须早于下一段首条候选。整个主段按时间向前滚动，早期已到期的标签可参与之后的开关。
* [补充清单](rolling/clocks.csv.gz)每 30 天在此前 450 天中的最早 360 天重新拟合原量价，后 90 天只作分数预热。recent_fit 是纯重训的分钟对照，blend 将其与原静态分数等权混合。没有根据目标月的数量补选。[比较区间](results/paired.csv)使用从首日起 104 个七日块，空档保留在日历中，固定种子 23046 配对重抽 10,000 次。两侧及合计按各自入选数计算，不混合计时和市场。区间只描述该历史，未校正历轮多重尝试。

## 公开成交与复核

[主要档案](prints/sources.csv)覆盖 553 个 UTC 日，470 日所需时点由前序研究完全覆盖，另 83 日需查官方日档。2,944 个去重端点中，2,544 个与前序逐条一致。[补充档案](more/sources.csv)再查 164 份日档以补齐 676 个新端点，日期可能重叠。报价单位为万分之一 USDT，时间为 UTC 毫秒。每个目标时间均查验前笔早于目标、本笔不早于目标、两笔编号连续。原始 ZIP 用币安官方 SHA-256 校验。单条净幅按方向毛幅减去资金支出，再减单边成本乘以（1＋末价/首价），单位为基点。资金费按首笔后至末笔止的结算计入，沿用上游标记价或对应收盘价近似。成本是情景假设。

如需联网重新提取本轮增加的日档，用 curl 读取公开归档，缓存只存所需成交和摘要。继承的日档可按[上一轮](../dual-clock/REPRODUCE.md)和[量价对照](../frequency20/REPRODUCE.md)逐级重取。

```bash
python -B collect.py "$d/cache" "$d/prints"
python -B collect_more.py "$d/rollcache" "$d/more"
diff -rq prints "$d/prints"
diff -rq more "$d/more"
```

* [选时复核](policy_checked.csv)从相同原始行情和已知异常重建形态，逐日顺序更新门槛，检查 240 组双目标模型的标准化及正则化梯度，最大单位样本梯度残差小于 9.53×10⁻⁸。核对两所主实验 31,261 行、补充实验 27,938 行候选，以及 124 次更新。两表候选有重合。
* [核价复核](execution_checked.csv)从相邻成交重算两种送达下的方向、成本、分组和区间。跨方案去重后共 1,900 组时点与延迟，无缺失，费用及毛净幅最大绝对差小于 1.11×10⁻¹² bp。两种延迟来自同一批信号，不能当成独立提醒。
* [路径复核](bars_checked.csv)逐分钟重算 62,522 组候选与延迟、1,344 行汇总、96 行分项归因、48 行开发分项、496 次输入后续检查。按 24 种输入加入顺序逐次比较，以复核全部子集加权差。独立指算法实现相互核对，使用相同的数据源和上游适配器。
