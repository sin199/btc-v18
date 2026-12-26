# 复算与交接

## 最短检查

本目录属于研究分支 `research/pre-touch-34fb24f`，从 [research/shared 的 34fb24f6](https://github.com/sin199/btc-v18/commit/34fb24f6) 单独开出，所有提交仅新增本目录。可在空目录拉取，不必切换已有工作树。快速核对只需要 Python 3.10 或更新版本及标准库。

```sh
git clone --single-branch --depth 1 --filter=blob:none --sparse \
  --branch research/pre-touch-34fb24f https://github.com/sin199/btc-v18.git btc-pt
cd btc-pt
git sparse-checkout set research/shared/pre-touch
cd research/shared/pre-touch
python3 -IS -B quick.py
```

脚本先比对 SHA-256 清单，再从观察账本与确认账本按两种价格重新计算。它不查询交易所。研究程序使用断言，不能用 Python 的 -O 或 -OO。

## 从公开行情重建

Linux、Python 3.12.14、Git、curl、GNU diff/coreutils。请在仓库外留约 2 GB 工作空间。计算使用的包版本已锁定。不同平台的 BLAS 或压缩库可能改变末位或压缩字节，遇到不同先保留差异，不要改已有摘要。

```sh
set -eu
d=$(mktemp -d)
python3.12 -m venv "$d/env"
. "$d/env/bin/activate"
python -m pip install -r requirements.txt
sh repeat.sh "$d/cache"
```

[复算脚本](repeat.sh)先检查摘要和 10 项测试。原四类 244 个 ZIP 按 [sources.csv](sources.csv) 的官方摘要获取或验证，1,856 个新增 ZIP 使用 [collect.py](collect.py) 校验官方摘要并与 [extras.csv](extras.csv) 对照。中断可复用原缓存。独立重建所有输入，不覆盖已发表的上游文件。每次用新临时目录，逐步比较训练参数、分数、选择、明细和复核。下游读取当前目录的锁定上游，必须先通过上一步字节比较。本次全流程用已校验的本地公开 ZIP 缓存复跑，未重新下载第二套全部行情。脚本 15 组比较和输入概况逐字节一致。

- [基础源复读](check_inputs.py) 与 [market.py](market.py) 沿用 [FA06](https://github.com/sin199/btc-v18/tree/925d9a8e/research/shared/failed-auction) 原文件。新增双解析 [prepare.py](prepare.py) 和 [check_extras.py](check_extras.py) 互相独立。原始归档不入库。详见[缺口与时间](INPUTS.md)。
- [候选和模型复核](verify_calls.py) 用另一套滑动窗口重建 4,430 个训练候选、1,436 个参照候选和 10,970 个测试候选。复算特征、训练标签、截尾、标准化、18 个逻辑回归的惩罚目标梯度、概率、排名和冷却。梯度检查用于验证拟合解，没有重新选择参数。[记录](calls-check.json)
- [价格复核](verify_time.py) 从逐行核对过的行情数组按分钟独立扫过 32,910 个观察窗口、8,463 个确认窗口和 15,897 个全市场波段。检查首次穿线、同一分钟双向、零量、资金费、固定终点和重新计时。[记录](time-check.json)
- [报表复核](verify_tables.py) 从已核价记录重新分组，逐项比较 1,671 行报表、23,646 个数值（含缺测位置）。按月块抽样直接对数组索引求和，独立检验主程序以月权重计算的结果。[记录](tables-check.json)

## 字段与边界

T 为观察判断时刻，U 为目标线首次被碰到的分钟收完。t/u 均为 UTC 毫秒。观察价取 T+d 分钟开盘，确认价取 U+d 分钟开盘。两者各自独立向后 30 分钟。以分钟开盘作为理想化的公开参考价。价格整数为美分，Excel 中已换算成 USDT。每端成本均按对应名义金额扣减，含起止之间左开右闭的 8 小时资金费，用结算前一分钟标记收盘计值。标记缺失不填充，无法算净幅时不剔除方向记录。

- [PT01 清单](calls.csv.gz) 的 a 标记上沿 +1、下沿 −1，预测方向看各模型 side 字段。1 为发出，0 为未选或参照期，−1 为冷却拦下。[字段说明](LOCK.md)
- [PT02 清单](cross-calls.csv.gz) 直接按 a 判断。C 为完整穿线目标，CP 只有价格，D 学方向，G 是简化首达概率。各自独立冷却。历史排名在各自模型、方向内计算。
- [PT03 清单](confirms.csv.gz) 在观察后监测首次触线。watch 是 PT02 的动作。wait 是从 T 到首触分钟起点的分钟数，u 为该分钟结束。outside 表示收在界外或边界上。C 保留原观察中合格的确认，C60 额外按 U 冷却，All60 在全部候选中按 U 冷却。三者的时点可能重叠。
- 方向是 end 与 entry 的严格涨跌。主测试延迟 2 分钟。提前判断在 30 分钟期内逐分钟处理，同时触及两侧阈值不判对，无法知道先后。最强基线在每次重抽时重新选取，均匀少发按同月同向的入选数量算条件期望。区间基于原 T 归属的整月重抽 10,000 次。分侧的单向恒多或恒空对照天然与同侧判断相同，主要解释合计对比。
- 年度从每年 12 月 1 日 UTC 起。训练 [2022-01-01, 2023-05-31)，参照 [2023-06-01, 2023-11-30)，测试 [2023-12-01, 2026-12-01)。训练和测试的最后 36 分钟不发出候选。三段之间留足跨期标签间隔。

## 导出阅读材料

安装 Noto Sans CJK Regular 和 Bold 字体，路径见 [mobile.py](mobile.py)。表格生成器用 openpyxl 从头回读全部 6 张数据页并与导出值逐格比较，另有一张说明页。全表静态，不请求网络。

```sh
python -m pip install -r requirements-export.txt
out=$(mktemp -d)
python -B workbook.py "$out/review.xlsx"
python -B mobile.py "$out/pre-touch.png"
```

## 阶段记录

- PT01 [登记](https://github.com/sin199/btc-v18/commit/679fa3a1) → [定义与数据](https://github.com/sin199/btc-v18/commit/8683dcec) → [实现](https://github.com/sin199/btc-v18/commit/723f386a) → [行情](https://github.com/sin199/btc-v18/commit/9744bcd1) → [模型](https://github.com/sin199/btc-v18/commit/eefd0165) → [预先锁定](https://github.com/sin199/btc-v18/commit/21758745) → [结果](https://github.com/sin199/btc-v18/commit/002c6276)。
- PT02 [追加登记](https://github.com/sin199/btc-v18/commit/5cbfde99) → [实现](https://github.com/sin199/btc-v18/commit/24b70c2e) → [锁定](https://github.com/sin199/btc-v18/commit/d07cf8a8) → [结果](https://github.com/sin199/btc-v18/commit/8a02377e)。
- PT03 [计时审查](https://github.com/sin199/btc-v18/commit/2531b355) → [确认清单](https://github.com/sin199/btc-v18/commit/17b1b0ad) → [重定价](https://github.com/sin199/btc-v18/commit/5ae0a067) → [结果](https://github.com/sin199/btc-v18/commit/19154157)。
- [独立模型检查](https://github.com/sin199/btc-v18/commit/c8962e85) → [时间和价格](https://github.com/sin199/btc-v18/commit/a5b067fe) → [统计复算](https://github.com/sin199/btc-v18/commit/436bbf53) → [阅读材料](https://github.com/sin199/btc-v18/commit/8c4dc698)。

本轮只提交独立研究分支。保留前轮研究、其他分支与原始失败结果。未使用未开放前瞻、账户、部署、看板或推送任务。
