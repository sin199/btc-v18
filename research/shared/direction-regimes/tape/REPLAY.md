# RG04 · 复算指引

所有命令从 `research/shared/direction-regimes` 执行。[预案](PLAN.md)是本次试验的判定依据。重跑后下游只能使用与已公布锁定文件逐字节相同的预测。原来的 RG01 至 RG03 和附加检验文件保持不变。

## 怎样运行

先按[总复算说明](../REPRODUCE.md)准备 Python、依赖、独立临时目录 `$work`，并完成 `replay.sh` 的公开市场数据准备。先前已经通过主复算的缓存可直接使用。`$work/cache/raw` 应包含已核对的币安分钟、标记价、资金费文件及数组。本轮不依赖任何交易账户或签名接口。

```bash
export RG_JOBS=3
bash tape/replay.sh "$work/cache" "$work/agg" "$work/tape-run"
```

首次会读取 592 个 UTC 日期的官方校验文件和聚合成交日包，下载量约 9 GB。可以将 `RG_JOBS` 设为 1 以降低并发和内存需求。新输出目录不得已存在。下载中断可保留 `$work/agg`，下次换一个新输出目录继续。若需重新独立读取原始数据，请提供全新日包缓存。已持有官方日包时可直接在日缓存放置原名的 ZIP 及 .CHECKSUM 文件。

- [文件索引](source.py)只根据原 G 的时点确定日期。日包与[固定来源](sources.csv)中的摘要比较。在没有本地 ZIP 的情况下，下载字节只在本轮进程内用于核验和提取，缓存保存校验文件和经过两种实现比对的窗口数据。缓存用于复算时会比对[锁定清单](locked/archives.csv)与逐日数组的摘要。重复使用缓存不等于重新取得原始市场证据。
- [读取程序](archive.py)逐日解析并检查整份数据的时间与聚合编号，选出每个 T 起 36 分钟。另一份[整数解析器](independent.py)用字节定位与十进制拆分另算每秒汇总。跨 UTC 午夜的窗口拆成两片后拼接。同秒多笔按成交时间、聚合编号选第一笔。成交量单位为千分之一 BTC，价格为美分。买方为做市方时计主动卖出。
- 每秒一行依次为首笔 UTC 毫秒、首价、最高、最低、末价、主动买量、主动卖量、聚合记录数。完整来源但该秒无成交用 0，占位不作成交价格。缺来源为 −1，训练程序不可读取的未来部分为 −2。两份时间顺序不同的记录不能任意互换。
- [时间窗](windows.py)只把初始 90 秒交给特征计算，训练标签须满足最后一个允许报价的采样窗整体在训练截止前。[模型](predict.py)只读[90 秒输入](locked/inputs.csv)和[已到期标签](locked/train.csv)。[权重](locked/weights.json)按截距再按列顺序，多头在前、空头在后。[判向清单](locked/calls.csv)内 C、F、G 为分数差乘一亿后的有符号整数，方向看符号。`screen` 仅标识旧名单，不参加训练和分数计算。
- [时间隔离检查](guard.py)把模型不应见到的测试期数据替换为别的数值，再逐月扰动当月及后续输入，检查训练参数与更早的判断是否不变。此检查只覆盖已实现的数据路径，不能消除人看过历史后再设计试验的影响。
- [价格](prices.py)与[主计分](score.py)在预测锁定后才使用检验期的后续成交。按计划收到时刻而非真实用户操作划分 30 分钟观察窗。起点和终点都取各自起算后 10 秒内的首笔公开成交。秒内价格先后未知时，首次上下双触不计提前。资金费用成交本金折为基点，按结算前最后完整分钟标记价及归档费率计算。若起价为 A、终价为 B、方向取 ±1，净基点为方向乘以一万倍的价格涨跌幅，再扣带方向的资金费和每端成本乘以 `1 + B/A`。
- [独立重建](rebuild.py)直接读取分钟、费率和标记月包，按日期重新拼接窗口，使用牛顿迭代求解含 L2 正则的回归。[独立计分](check.py)另算首触、价格、漏报、延迟转换、成本与月度区间。复核程序没有调用主模型和主计分模块。二者共用同一批行情。

## 只生成复盘表

无需下载原始行情。另按[表格依赖](../review/requirements.txt)安装 xlsxwriter 和 openpyxl。使用锁定表和结果即可生成并读回验证。

```bash
python3 -m pip install -r review/requirements.txt
python3 -B -W error -m tape.workbook "$work/RG04.xlsx"
cmp tape/RG04.xlsx "$work/RG04.xlsx"
```

两份逐条表分别按判断时间列出 UTC 和北京时间。月度按判断时点所属 UTC 月。工作簿只含静态数值，无外部数据链接。旧的 737 条与后段 665 个时点部分重叠，不能当成 1,402 个独立观察。

## 重算方向偏移的事后诊断和手机图

在主结果已有精确匹配后运行。以下命令不改原 C、F 权重，不从后段估计常数。去偏诊断在看到失败后登记，不能替代主检验。

```bash
python3 -B -W error -m tape.symmetry.decompose tape/locked "$work/sym-lock"
diff -qr tape/symmetry/locked "$work/sym-lock"
python3 -B -W error -m tape.symmetry.compare "$work/sym-lock" tape/results "$work/sym-results"
diff -qr tape/symmetry/results "$work/sym-results"
python3 -B -W error -m tape.symmetry.verify "$work/sym-lock" "$work/sym-results" "$work/sym-check.json"
cmp tape/symmetry/check.json "$work/sym-check.json"
python3 -B -W error -m tape.mobile "$work/RG04.png"
cmp tape/RG04.png "$work/RG04.png"
```

图形的字体要求同前轮，使用 Noto Sans CJK 的 Regular 与 Bold 两个 TTC 文件。完整主复算的文件和追加诊断一同保留。可只运行 `python3 -B -W error -m unittest tape.test_archive tape.test_fit tape.test_score tape.test_audit` 检查 18 个边界和回归用例，这些用例不能代替带市场数据的重建。
