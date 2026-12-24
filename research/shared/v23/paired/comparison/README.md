# V23 · 同所逐笔核验总表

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
