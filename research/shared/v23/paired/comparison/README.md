# V23 · 同所逐笔核验总表

[下载离线页面](files/V23.html?raw=true) · [中文工作簿](files/V23.xlsx?raw=true) · [逐条 CSV](files/V23.csv?raw=true) · [次日三版本结果](../confirmation/README.md)

截至北京时间 2026-12-25 14:05，三批签发的各期限均已核到相邻成交。D3 在修正副批的 30 分钟为 137/206（66.50%），次日复核为 19/48（39.58%）。该优势未能保持。60 分钟主项也未通过。研究程序的签发时钟不代表某人实际看到页面的时间。

把已经核验的方向及成交证据做成可筛选的单文件页面、工作簿和 UTF-8 CSV。静态页面可以离线使用，只有点击原件链接才打开 GitHub。它不会请求报价、重算方向、发信或采集个人数据。

* 主批按 D1、D2 共同签发时刻起算。D3 列留空。
* 修正副批按 D3 签发时刻重新起算，未修改主批的终点。两个批次的行情重叠。
* 次日复核等前两批的预定核价时段都结束，再从一笔新成交起算三个版本。各批次、各个期限分别统计。页面默认最后一批的 60 分钟主项，点击 30 或 45 分钟即可切换。
* 每个期限卡片显示该批新候选模型的正确数、已核验数和准确率，下方横条与固定方向、顺逆势以及旧版本逐项对照。范围可选全部、首次到期前已存证、非重叠抽查。明细筛选不改变上方分母。未到期、未核到成交与没有签发原件是三种不同的状态。
* 工作簿中第一张表以逐条记录为公式数据源，第二张按实际涨跌分别统计识别率。编号、时间和摘要文字保留原样。原件摘要对应同一时点的三条期限记录。

## 离线构建

在 research/shared 的 paired 目录内执行。先按各自文档取得三份经过独立程序复核的结果。每个报告目录包括 results/paired.csv、results/summary.json、publication.csv 和 sensitivity.csv。最后一批的 sensitivity.csv 位于 results 子目录。HTML、CSV 和工作簿均由同一份已核数据生成。

```bash
tmp=$(mktemp -d)
python -B comparison/build.py report d3/report "$tmp/files" --common confirmation/report
python -B comparison/test_report.py "$tmp/files/V23.html"
```

依赖 XlsxWriter、openpyxl，网页测试另需 Playwright 与 Chromium。测试隔离浏览器网络，检查从手机到桌面四种尺寸、批次、期限、统计范围、明细筛选、逐笔详情和下载。阶段报告需另加 --partial，缺少次日复核时可省略 --common，不能将阶段报告当作最终结果。

[时钟和成交一致性](CLOCKS.md)是补充复核。用三个窗口的原件、到期相邻证明和扩展成交页，合并检查同一交易编号，并拆开换时钟与换方向各自增加的正确数。以下路径变量指向三个证据分支各自的 window 目录。

```bash
python -B comparison/clocks.py "$main_ledger" "$d3_ledger" "$tmp/clocks" --common "$common_ledger"
(cd comparison && python -B -m unittest -q)
```

## 延续、反转与分数排序

[事先写定的分组](DIRECTION.md)只检查已有预测的判别能力。以下命令先确认 D3 输入的主批散列，然后以签发时刻的预测、最近两个小时实际收盘和两个相邻到期成交计算各侧识别率、四类方向及排序。前段和后段是同一副批的子集。后段的 120 个位置在 1e63e7b 提交之后才到来。缺一侧实际行情时，平衡准确率及 AUC 留空。次日复核之前不判断条件是否重复成立。

```bash
python -B comparison/direction_check.py "$main_ledger" "$d3_ledger" "$tmp/side" --common "$common_ledger"
```

输出的 turns.csv 依次列举涨后涨、涨后跌、跌后跌和跌后涨。conditions.csv 比较最近两个小时同向与交替时随后延续的比例，discrimination.csv 把预测准确率、实际涨跌两侧识别率和未更换阈值的原始分数排序分列。包含全体、非重叠和两小时分块。不靠事后选择分数切点重建任何预测。

页面和工作簿另列签发前一小时与实际到期方向相反时的判断，以及延续行情中误判反转的次数。平衡准确率将实际上涨和实际下跌两侧的比例等权平均，缺少任一侧时不计算。

## 模型改变判断时的准确率

这项描述性检查追加于 2026-12-24 17:36 UTC，已看到副批 115 组 60 分钟结果。此前分析的是实际行情是否转向。这里单独问模型改判后能否说对下一段涨跌。保持所有模型、起点、期限与通过标准不变，结果不作为筛选信号的条件。

每个模型在同批、同期限下和紧邻的前一个五分钟位置比较。两份原件有效，且起点成交编号、成交时间、签发时间确实向前推进，才可判定为改判涨、改判跌、再次判涨或再次判跌。首条和漏发后的第一条列为无前条。未签发没有方向，不能沿用上一次方向跨越缺口。分组只使用签发时已知的信息，不要求前条先到期。

每组只按本条的真实起点和到期成交计分。各类正确数和分母加和须等于原表。选择非重叠或提前存证时只筛选当前条，前条仍按原时间序列查找。连续同向只证明研究程序用新行情给出相同方向，不能说明个人页面是否刷新。每五分钟的相邻结果高度重叠。

## 30 分钟后续核查

[提前划定两个时段](SHORT.md)后，按两批完整核验结果计算。以下命令仍在 paired 目录执行。输出包含已核验、缺测、未提前存证、各模型与固定方向的正确数，以及预先按时间间隔抽取的时点清单。

```bash
python -B comparison/short_check.py d3/report confirmation/report "$tmp/short"
```

[逐段摘要](report/short/summary.csv) · [抽中时点及原件摘要](report/short/slots.csv) · [相邻两小时延续条件](report/directions/conditions.csv) · [分侧识别与分数排序](report/directions/discrimination.csv) · [时钟影响](report/clocks/combined.json)

预先指定的 60 分钟延续假设未得到两段共同支持。次日复核时，前两小时都涨的 16 组中只有 5 组随后继续上涨。前一小时涨、再前一小时跌的 11 组中有 8 组继续上涨。相似地，连续两小时下跌后继续跌的为 1/7，先涨后跌再继续跌的为 6/14。这四组高度相关，不能据此直接把旧预测反过来用。

## 中文明细与原件核对包

在得到上述三个完整账本、结果及比较报告后，从 paired 目录运行以下命令。原始证据应来自相应 Git 分支且无未提交修改。用三个账本中不同的文件路径指向各自的 window 文件夹。

```bash
python -B comparison/pack.py "$tmp/files" "$main_ledger" "$d3_ledger" "$common_ledger" "$tmp/V23-evidence.zip"
```

解压后可直接阅读中文网页、CSV 和工作簿。另有仅用 Python 标准库的 `python -B check_export.py` 核对工具。它会逐条检查原件摘要、起点、相邻成交、扩展回查、真实方向与 CSV 分数。文件清单用于识别损坏或改动。要核对首次提交的历史，仍需使用[主批](../REPRODUCE.md)、[副批](../d3/README.md)和[次日复核](../confirmation/README.md)的 Git 核查步骤。
