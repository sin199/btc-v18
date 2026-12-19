# V22-08 复算说明

在包含本轮提交的仓库根目录开始。使用 Linux、Python 3.12 和 [研究依赖](../../requirements.txt)里的 NumPy 2.3.5、SciPy 1.17.0。不要禁用断言。模型不读取旧权重、历史项目的样本或交易客户端。已归档 OKX 响应，主复算完全离线。

```bash
set -eu
w=$(mktemp -d)
cd research/shared/v22-payoff
sha256sum --quiet -c SHA256SUMS
python -B test_payoff.py
for run in 1 2
do
  python -B feed.py evidence.jsonl.gz "$w/data$run"
  diff -qr inputs "$w/data$run"
  python -B forecast.py "$w/data$run" "$w/clock$run"
  diff -qr frozen "$w/clock$run"
  python -B score.py "$w/data$run" "$w/clock$run" "$w/result$run"
  diff -qr results "$w/result$run"
  python -B verify.py evidence.jsonl.gz "$w/data$run" "$w/clock$run" "$w/result$run"
  python -B follow.py "$w/data$run" "$w/clock$run" "$w/result$run" "$w/extra$run"
  diff -qr -x '*.png' attribution "$w/extra$run"
done
```

改用不同浮点库或压缩库可能出现末位或字节差异。图表另用 Pillow 13.0.0 和 Noto Sans CJK SC。仍在本目录可执行 `python -B chart.py attribution/folds.csv NEW_FIGURE.png`。数据以 CSV 为准。

## 阶段记录

| 提交 | 内容 |
|---|---|
| e063ffe | 首次行情请求前冻结假设、窗口、门槛、费用与裁决 |
| 0735d61 | 固定匿名公开请求规则 |
| 166bf11、1979131 | 解析、学习、实时可执行的选择、延迟结算及单元测试 |
| 8de9ba6 | 原始行情、缺测与重建质量 |
| 3f8fedb | 12 折参数、逐时预测、首次过线选择和观望，先于计分 |
| 1ad04e2 | 统一结算及另一套核验程序 |
| 46f55a2 | 看到主结果后另行登记的差异拆分 |

## 文件与边界

- `collect.py NEW_CACHE` 用 Python 执行时只请求 OKX 公开历史。另用 `python -B collect.py NEW_CACHE --pack NEW_FILE.gz` 打包。再次请求的本机时间和交易所修订可能变化。离线复算只使用 evidence.jsonl.gz 的成功响应原文、公开 URL、时间和摘要。历史请求时间不等于当年行情到达时间。
- inputs/bars.npy 是从 2020-09-10 00:00 UTC 开始的规则五分钟网格，列为 OHLC、张数、BTC 量和 USDT 额。不可用整行 NaN。inputs/repairs.csv 逐格记录真实问题。masked.csv.gz 只含预选时段中原本有效的五分钟线。时间字段为开盘毫秒。
- frozen/models.json 的 train_start、cal_start、start 是拟合、校准、检验起点，last_label 是最后使用的训练标签收盘。预测特征顺序见 forecast.py 的 COLS，参数矩阵依次为方向、上涨条件幅度和下跌条件幅度，首项为截距。p 为上涨概率（平分半票），U、D 均以正 bp 表示。分数 P、S、J 定义和固定阈值见 [方案](PLAN.md)。每个整点结束后才允许使用该时点判断。实际标签不会进入同折的预测与选择，之后的折按预定日历滚动。
- frozen/choices.csv 里 block 为四小时段开始，P、S、J 是被选中的 T，均为 UTC 毫秒。后缀 _s 为方向，_forced 为最后一格没达到门槛仍选，plus 为 J+ 是否保留。空白为没有可用判断。results 各段的 ledger.csv 另列缺测、无法定价、明确观望与可定价。T+5 开到 T+35 收，中间六根五分钟。另算 T+10 开至 T+40 收。净值相对入场名义金额，不计资金费、杠杆、复投或实际冲击。
- summary.csv 的 selected、priced 和 forced 是各自全量，evaluated 是 P、S、J 的三方共同可计价数或 J+ 的可计价参与数。break_even_per_side 为全组毛变化之和除以进出两端相对名义金额之和。tests.csv 的 J+ 使用全体可评价块，含真实观望。changed.csv 只看各对比真正选时不同的块。forecast.csv 以全部可计价整点评价预测，不能替代实际参与效果。attribution/ 仅属[事后补查](FOLLOW.md)。
- verify.py 独立从公开响应核对成交与缺测、按相反顺序重算特征、重建拟合边界、检验三组一阶最优条件，逐折计算门槛、按每个时点依次还原选择、逐笔复核两种延迟的净变化，并用展开日期矩阵重算区间。针对封存的这一批价格，它明确断言没有一处自然缺口具备五根完整有效分钟；新数据应另开检验。
