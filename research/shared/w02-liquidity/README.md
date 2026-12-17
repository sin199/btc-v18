# W02 复算与交接

[研究结论](report.md) · [主方案](plan.md) · [输入核验](sources.md) · [看过主结果后的追加方案](followup.md)

W02 检验在近期行情相似时，分钟主动成交、持仓变化和可用盘口能否改善启动前排序。保留全部失败对照。与 W01 一样，使用已多次分析的归档数据。所有计算在本地完成，无账户、推送或部署操作。

## 离线验证

从共享分支仓库根目录执行，使用 Python 3.12、Linux、GNU coreutils 和 [V18 固定依赖](../../requirements.txt)。若尚未安装，可先运行 `python -m pip install -r research/requirements.txt`。不要加 `-O`。复算只读已提交的输入和原版依赖，不请求网络，不覆盖既有目录。

```bash
set -eu
w=research/shared/w02-liquidity
out=$(mktemp -d)
(cd "$w" && for m in INPUTS.sha256 SHA256SUMS TRANSFER.sha256 AUDIT.sha256; do sha256sum -c "$m"; done)
python "$w/replay.py" --output "$out/results"
python "$w/transfer.py" "$out/results" --output "$out/transfer"
python "$w/audit.py" "$out/results" "$out/transfer" --output "$out/audit"
for d in results transfer audit; do diff -rq "$w/$d" "$out/$d"; done
```

[重放程序](replay.py) 校验 V18、W01、codex-b 及四版研究依赖。三轮主回放、追加实验和复核的结果逐字节相同。复核重建 19,058 个训练配对和 17,940 个测试配对，主回放核对 7,416 条模型提醒记录、3,861 行模型与事件组合、540 行压力统计。不同平台的浮点末位与压缩字节可能有差异。日后共享分支改动输入时，可在本轮报告提交对应的工作树复核。

可选的原始数据复采使用 curl 访问两所公开历史市场数据。原始币安压缩文件保存在仓库外。OKX 接口历史有保留期限，归档也可能事后修订。差异请另存，主复算仍用已提交输入。

```bash
w=research/shared/w02-liquidity
tmp=$(mktemp -d)
python "$w/collect.py" --cache "$tmp/bn" --output "$tmp/check"
diff -rq "$w/inputs" "$tmp/check"
```

## 实现与检查

- [输入](inputs/) 含 182 份币安日包摘要、旧归档与公开五分钟 OI 的差异、OKX 日线一致性表和两所四小时 OI。oi.csv 的 ts_ms 表示币安快照时刻、OKX 区间标记时刻。两者可用时间分别加 5 和 245 分钟。OKX 的 okx_ok 为假时保留原数供审计，计算时设成缺测。两所只读各自的数据。
- [预测](liquidity.py) 从 W01 加载五分钟行情与输入掩码。前两分钟主动净量占比和价格冲击，与后三分钟流向和价格恢复分开。扫荡由当根越过此前 12 或 48 根极值后收回衡量。盘中 OI 变化是当前可见的 BTC 持仓相对 4 小时、24 小时前的对数差。币安盘口特征滞后五分钟，观察近档两侧早晚失衡变化及前两分钟净主动流对侧的深度变化。OI 增减无法辨认开多和开空，档位变化无法辨认真实挂单队列。
- 三个拟合段使用独立标准化、匹配和门槛。对同一事件的所有正时点与最近对照分配总权重 1。配对差向量与反向差向量各一半权重。只在训练期用标签拟合。测试配对在发信后形成，专供评估，不用于校准或发信。测试期配对诊断要求起点和终点都在本段且时点标签到期，实际发信在三个段之间连续，段间冷却不重置。
- Neutral 使用 V18 封存的对称路径分数。原每段校准尾部隔离了 12 根，动态重校准从次日起会需要其中部分时点。这里用本段训练期路径库和原独立模拟函数补算这些时点。第一日门槛仍与固定版一致。每次只采用当日零点前已过 12 根的历史分数。
- [追加程序](transfer.py) 不重新训练，直接以冻结分数对比两个时点集合的方向选择。[复核程序](audit.py) 按原价格差重建标签和事件、全数组重找最近邻、从决策重建冷却发信，复核 OI 生效时间、每条成本、压力测试和两类分块区间。分别扰动六段中点后的价格、分钟主动流、OI 和可用深度，确认中点及以前的新模型分数、门槛与方向概率不变，后段分数确有变化。该扰动固定 V18 掩码及原路径分，不独立重写拟合求解器，也无法检验实际行情传输延迟。
- 阶段提交依次为主预案 7def62e，数据问题记录 ea0f4a7，输入 0e2c9d5，模型 4a7559c，结果 466a22a，追加诊断预案 1d61f13，追加代码 7d98ce8，追加结果 7ca1f70，复核 47e8e2c。起点 fd945a9。

## 文件口径

| 文件 | 内容 |
|---|---|
| [folds](results/folds.csv) · [decisions](results/decisions.csv.gz) | i 为自 2025-12-16 UTC 零点起、从零编号的五分钟开盘行。决策收盘毫秒为 1765843200000 + (i + 1) × 300000。seg 275、305、335 从 9 月 17 日、10 月 17 日、11 月 16 日开始。ready 假为不可用，未运行的模型留空。1 多、−1 空、0 观望。long 和 short 分别预测本侧扣费后为正，两者可同时较低 |
| [训练配对](results/train_pairs.csv.gz) · [测试配对](results/test_pairs.csv.gz) | e 为事件终点，pos 为合格提前时点，neg 为匹配的非启动时点。weight 按事件归一。distance 为标准化后的欧氏距离，方法列为正例分数高于对照计 1、平分 0.5、低于对照计 0 |
| [排序](results/ranking.csv) · [主检验](results/tests.csv) | seg=0 合并三段，每事件等权。win 表示配对排序胜率。delta、lo、hi 用小数表示排序胜率差和双侧区间。ranking、alerts、net 和 direction_net 各自检验排序、预警、原方向净均值和独立方向模型净均值 |
| [提醒](results/alerts.csv.gz) · [事件](results/events.csv.gz) · [变化](results/changes.csv) | 发信和事件按各自开盘行归段，允许跨段配对。early 表示首次 0.25% 前至少十分钟。提醒按 i 比较，命中按事件终点 e 比较 |
| [总表](results/summary.csv) · [分段](results/periods.csv) · [状态](results/regimes.csv) · [压力](results/stress.csv) | 方向正确率从提示收盘算，延迟正确率从实际模拟入场算。gross_bp、net_bp、funded_bp 依次为毛变动、计双边费和滑点后、再计实际资金费后的单条平均基点。状态按提示时刻划分，高波动为超过训练中位数，趋势为小时方向效率大于 0.5 |
| [十分钟漏报](results/misses.csv) · [普通误报](audit/false.csv) | 漏报按事件、误报按未配对提醒计，分母不同。前者含 early 命中，后者按满足的最远条件互斥归类。零计数类别省略 |
| [方向追加检验](transfer/paired.csv) · [明细](transfer/) | Direction 重列以方便同口径核对，不能重复计数。Transfer 为 Neutral 时点的追加诊断。lo、hi 为净均值差区间，net_lo、net_hi 为替换方向后自身净均值区间，单位 bp |
