# 如何独立复算这两组预警

[手机图](report/btc-usd.png) · [结论](README.md) · [方法和数据](EVIDENCE.md) · [补充计时](pulse/precision/README.md)

Linux、Bash、Python 3.12。以下目录都在新的研究副本中。只需读取公开行情，不需要交易账号、API 密钥或下单程序。研究截止为 2026-12-01 00:00 UTC 之前。无需拉取线上或前瞻分支。

## 只取需要的历史文件

~~~bash
git clone --depth=1 --filter=blob:none --no-checkout --single-branch \
  --branch research/usd-spot-f96c050 https://github.com/sin199/btc-v18.git btc-usd-review
cd btc-usd-review
S=/research/shared/direction-regimes
git sparse-checkout set --no-cone "$S/usd_spot/" "$S/margin_clock/" "$S/receipt_path/" \
  "$S/market.py" "$S/sources.csv" "$S/onset_clock/" \
  "$S/index_gap/rank-lock/decisions.csv.gz" "$S/index_gap/rank-lock/days.csv" \
  "$S/index_gap/rank-days.csv" "$S/index_gap/rank-market/first.npz" \
  "$S/index_gap/chronology-lock/decisions.csv" "$S/premium/market/waves.csv.gz"
git checkout --quiet
git rev-parse HEAD
cd ".$S"
~~~

在上面最后一行所在目录下执行后续命令。压缩归档也可以将整个分支解压后进入同一目录。合作者继续修改分支时，先核对自己要复核的提交。

## 快速离线检查

只用 Python 标准库，无需安装第三方包或连接交易所。

~~~bash
python3 -S -m usd_spot.quick --digests
python3 -S -m usd_spot.pulse.precision.audit
python3 -S -m usd_spot.screen --demo
~~~

第一条校验本目录全部清单，按已存系数和特征复算原时点预测、持续性分组及容量证书。第二条用独立时点表和公开历史的逐条复核记录重新计算首触方向的汇总、匹配、重合与漏报。离线结果中 raw_minutes 为 0，表示未打开原始日包。两条都不能替代从原始行情重新训练。第三条只用原 X 的两档分侧命中数和候选方向名单，估一个宽松上限。USD 的示例上限 571 条已低于 600 条，考虑逐时点两档共同约束后更紧的上限是 561 条。屏幕显示 impossible 只针对原日历与给定目标。

若希望在不读取逐条测试答案的情况下先排除改向太少的方案，可将第一行输出存到本地新文件，保留每个 d，只将 side 替换成自己事前确定的 −1、0 或 1。0 表示不发。下面第二行读取未替换的模板时，检查的是 X 本身。工具检查有无可能，不能证明具有预测能力。

~~~bash
work=$(mktemp -d)
python3 -S -m usd_spot.screen --template > "$work/example.csv"
python3 -S -m usd_spot.screen --file "$work/example.csv"
~~~

## 从源数据重新训练及计分

使用有可用空间、可执行文件系统的外部工作目录。需要 curl、g++、unzip、Noto Sans CJK、支持 venv 的 Python 和常用 GNU 命令。本次验证使用 x86-64、Python 3.12.14、g++ 14.2.0、[固定依赖](../margin_clock/requirements.txt) 与 Pillow 13.0.0。建议预留数 GB 磁盘及内存。若公开接口返回限流，保留缓存并按响应等待，勿跳过校验。

~~~bash
work=$(mktemp -d)
python3 -m venv "$work/env"
source "$work/env/bin/activate"
python -m pip install -r margin_clock/requirements.txt Pillow==13.0.0
bash usd_spot/replay.sh "$work/cache" "$work/base"
bash usd_spot/supplement.sh "$work/cache" "$work/base" "$work/extra"
git status --porcelain
~~~

- [主程序](replay.sh)先核对摘要和单元测试，重读市场月包、资金费、仓位及美元现货。通过后从已冻结的旧提醒时点开始重新拟合、重排冲量、计分并独立复核。每一阶段与分支上的文件比较，通过后才读已校验的后续输入。旧实验的提醒日历、完整首笔行情和逐毫秒压缩路径作为已发布的输入保留。再次解码逐笔的范围是 36 个抽查日，其他天以整日首笔指纹和月包交叉检查。重建上轮原始日历与未压缩路径可另参考[上轮说明](../receipt_path/REPLAY.md)。
- [补充程序](supplement.sh)在主程序结束后处理 173 个交易日的边界。总压缩量约 5.04 GB，和另一次 36 天抽查重叠 10 天，不应相加成独立样本。逐日使用临时空间，仅缓存需要的成交。默认单日顺序处理，资源允许可设 JOBS=2。使用修复后的 [extract.py](pulse/precision/extract.py)，首次失败已[保留](pulse/precision/READERS.md)。两个程序的最后一行均须出现 PASS。评分结论本身未通过研究门槛，程序通过指数据和计算可复现。
- 主缓存为 months、bitfinex、raw、probe 和 days，依次是币安月包与补充标记日包、Bitfinex 分页、Bitstamp 5 分钟与 1 分钟分页、币安逐笔日包。precision 只保存经比较的目标成交切片。首次下载逐日、逐页核对，Bitfinex 从零下载需要遵守接口间隔。可复用缓存，输出参数每次要用新目录。若历史接口后来修订，请保留差异并单列版本，不覆盖旧证据。不同平台的优化器、序列化或浮点尾数可能导致逐字节比较失败，先比输入摘要、时刻和方向，避免更新冻结值来消除差异。
- 在 [cbc3cde](https://github.com/sin199/btc-v18/commit/cbc3cde4e70e842ab516e0dfdc2bc742eb37af0b) 的 GitHub 检出副本执行主程序通过。快进至 [c1c1bbb](https://github.com/sin199/btc-v18/commit/c1c1bbb7f702b9b439aa354bd424e707bc1505f6) 后执行补充程序通过，图和工作簿均与已提交文件逐字节相同。[19 项测试](VERIFICATION.md)及[表格反读记录](verify/report.json)可复核。
- 本次新副本复跑复用了本轮及上轮已经获取的公共缓存。未把缓存、原始成交文件或本地目录写入 Git。新环境从空缓存取数取决于来源当时的可用性。本轮独立复核指不同实现与新检出副本，不能替代独立未来样本。

## 只检查静态附件

~~~bash
python -m usd_spot.review_report usd_spot/report
out=$(mktemp -d)
python -m usd_spot.report "$out/report"
python -m usd_spot.review_report "$out/report"
~~~

图使用 Noto Sans CJK 的简体中文字形，字体位置见 [chart.py](chart.py)。工作簿使用中文列名、UTC 和毫秒时间，含筛选与冻结表头。复核脚本从文件反读价格、资金费、方向、两档成本、时点配对、首触边界和事件计数。字体和压缩库变化时按表格内容核对。
