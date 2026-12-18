# A05 · BTC 永续入场边界

[研究报告](report.md) · [预先提交的方案 b5b1dfd](plan.md) · [可编辑 Excel](BTC-A05.xlsx) · [离线 HTML](worksheet.html)

源于 @0x_exit 的交易博弈读物。两份工具都用主期每所、每个方向的第一条历史样例。Excel 在底部切换方向，蓝色区域可编辑，概率以 0 到 100 输入。HTML 下载后在支持本地脚本的浏览器中打开。样例退出价显示至小数点后两位，概率显示至百分数后四位，与全精度回放可能差几分钱。工作表计算的是估计的平均净值为零时的报价。输入不涉及账户、金额或交易执行。

## 计算

令多空方向 s 为 +1 或 −1，有利情景概率 p，两种退出价为 G、B，候选入场参考价 X。f 为单边手续费，h 为单边滑点，单位均为小数。对空方向 G 低于 B。计算如下。

```text
M = p × G + (1 − p) × B
A = (s − f) × (1 − s h)
D = (s + f) × (1 + s h)
净期望 / BTC = A × M − D × X
保本报价 = A × M / D
所需有利概率 = (D × X / A − B) / (G − B)
```

报价低于多方上限或高于空方下限时，给定情景下净期望为正。相等不参与。所需概率超过 1 表示该组情景下无解，负值表示 0 也已足够。预计退出均价来自每所过去 60 天严格已到期的模拟提醒，两种结果按历史有向变化的正与非正划分。当前波动用于将历史归一化变化还原为价格。只移动 p 会改变情景权重，并未得到额外证据。

[boundary.py](boundary.py) 只做情景计算。[forecast.py](forecast.py) 只读过去与复核时已有的收盘，输出边界。[study.py](study.py) 再关联归档开盘、首分钟成交收盘、到期和 A04 原配对。结果列 i 从 2025-12-16 UTC 零点按五分钟开盘计，t 为发信收盘毫秒，decision_ms 为下一根收盘，entry_ms 为下一开盘的模拟时间，两个时钟相接，未假定真实排队。c0 与 c1 分别为发信与复核收盘。bound 为滑点前界限，gap 为顺向剩余 USDT，正数表示有余量。n 和 similar 分别为历史总数和同状态数。mark1 缺档保留空值。saved_sum_bp 与 forgone_sum_bp 是等名义本金的单条 bp 加总，不能解释为账户累计收益。

## 从共享分支复算

Python 3.12，在仓库根目录运行。模型只读仓库已封存的数据，重新生成 W03 与 A04 输入的步骤见各自目录。

```bash
set -eu
python -m pip install -r research/requirements.txt
cd research/shared/a05-entry
for f in INPUTS.sha256 SHA256SUMS AUDIT.sha256 PUBLIC.sha256
do
    sha256sum --quiet -c "$f"
done
out=$(mktemp -d)
python -B study.py --output "$out/results"
diff -rq results "$out/results"
python -B -m unittest test_rules
python -B verify.py
```

复核用价格情景加权后的净值直接验证边界，未调用原边界函数。包含历史截断、方向不等式、无效输入与 paired 区间重算。本环境重复运行回放 CSV 逐字节相同。不同平台的浮点尾数可能不同。

可选工作表检查需要 XlsxWriter、openpyxl 和 Playwright，HTML 检查还需要系统 Chromium。

```bash
python -m pip install XlsxWriter openpyxl playwright
python -B workbook.py --output "$out/sample.xlsx"
python -B check_sheet.py
```

Excel 已核对四页的缓存结果、公式单元格和历史样例，未实测手机应用重算。HTML 测试在离线 Chromium 直接载入文档内容，覆盖 320、375、430、1024 像素宽度和输入异常。当前云浏览器禁止直接导航至本地文件，未测试手机文件管理器。
