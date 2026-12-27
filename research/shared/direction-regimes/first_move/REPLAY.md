# RG15 · 核验及交接

[中文结论](README.md) · [分侧训练](train.py) · [逐条计分](grade.py) · [完整入口](suite.py) · [本轮前的 RG14 市场档案](../premium/REPLAY.md)

## 从独立研究分支复算

仅使用开源依赖、研究目录内公开证据和 Binance Vision 历史。以 Linux x86-64、CPython 3.12、[固定依赖](../near/requirements.txt)为准。所有输出须写到仓库外尚不存在的目录。以下从包含本实验的研究分支开始，若分支有后续增量，可检出[本轮复算基准](https://github.com/sin199/btc-v18/commit/c851b57c1420a6a24e8c1e46d3aa867ea3eb54ef)。

```bash
git clone --single-branch --branch research/premium-restart-5693647 \
  --depth 1 --no-tags --sparse https://github.com/sin199/btc-v18.git rg15
cd rg15
git sparse-checkout set research/shared/direction-regimes
cd research/shared/direction-regimes
work="$(mktemp -d)"
python3.12 -m venv "$work/env"
source "$work/env/bin/activate"
python3 -m pip install -r near/requirements.txt
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export MPLCONFIGDIR="$work/font-cache"
(cd first_move && for f in *.sha256; do sha256sum --quiet -c "$f" || exit 1; done)
python3 -m unittest discover -s first_move -t .
python3 -m first_move.suite "$work/offline"
```

默认离线使用锁定方向、已公布的逐笔取价和逐秒数据，不需要另行请求行情。重算 20 份计分、诊断与核验文件。每一步先检查输入摘要，按新目录实际输出逐字节核对锁定结果，后续模块读取已核对的仓库版本。新增或改写的输出都会触发中止。最后的 all.sha256 是这次复算实际生成的文件清单。

如需从原始市场资料重新训练和核价，先按 [RG14 公开缓存说明](../premium/REPLAY.md)构建缓存。已有完整缓存时可跳过前两条 Python 命令。新缓存需要大量磁盘、网络和内存，分日逐笔档案初次解码耗时较长。缓存只包含公开市场数据，不要提交。静态图要求 Noto Sans CJK 的 Regular 和 Bold 字体，压缩库和字体版本不同可能改变二进制输出。

```bash
cache="$work/public"
export RG14_JOBS=3 CJK_DIR=/usr/share/fonts/opentype/noto
python3 -m premium.suite bars "$work/bars" --cache "$cache"
python3 -m premium.suite raw "$work/raw" --cache "$cache"
python3 -m first_move.suite "$work/full" --cache "$cache" --exports
(cd "$work/full" && sha256sum --quiet -c all.sha256)
(cd first_move && sha256sum --quiet -c "$work/full/all.sha256")
```

## 数据、时钟和复核

- **来源。** [官方月包索引](../sources.csv)和[独立日包核对](../premium/review/NOTES.md)保留行情来源、摘要与差异。新研究没有取用 2026 年 12 月或以后的市场数据。逐笔起终价格的存储单位是 0.01 USDT，工作簿已换回 USDT。时间戳 t 为 UTC 毫秒，lag、hit_sec、pre_sec 为秒，未发生的触及用 −1。价格 0 表示缺价。两档共用同一个方向，不能视作两个独立样本。
- **拟合。** [预案](PLAN.md)先于[模型实现](https://github.com/sin199/btc-v18/commit/3883cbd80fa01aa4d4f239a781d48defc6dcbcbc)，[锁定清单](https://github.com/sin199/btc-v18/commit/0842f5529afeb2b8d6c843615d6ac61a8d7ca603)先于[计分](https://github.com/sin199/btc-v18/commit/c37dd4bbde6149e21c2ca4ddd3f7bca5e6503109)。每半年按组重估，取此前四个日历月，所有训练标签在块起点前至少 24 小时结束。过去测试月份到期后可用于下个块。两种模型共用七项输入，多空分别拟合、两延迟各半权。输入只含锚点前 15 分钟和从锚点开始的第一分钟。方向由两侧线性分差确定，不能把分数解读为概率。
- **独立拟合复核。** 2,849,760 根分钟线，65,752 条训练行，16 个半年分组、64 个分侧拟合。[十进制解码和牛顿法](verify_fit.py)重建标签和权重。24 个训练起点出现过同一首触分钟内双侧到达，相应首触两侧记零。最大参数差约 2.26×10⁻⁷，缩放 10⁸ 后的整数分最大差 736，2,302 个时点的两套最终选向均相同。[输入与拟合检查](fit_check.json) · [回退计数](locked/counts.csv) · [权重](locked/fits.json) · [锁定判断](locked/votes.csv.gz)
- **价格与费用。** [独立读取逐笔秒记录](verify_market.py)重做 4,604 组收价和首触，核对 41,436 行模型与对照。8 组缺价都在早期 P，258 组跨资金费时刻。41,144 行可计算净变动，另有缺价或对照不判的行。净基点计算的最大差小于 6×10⁻¹²。只使用已核验缓存，没有重复下载全部逐笔日包。[市场检查](market_check.json) · [统计复核](verify_counts.py) · [核对数量](count_check.json)
- **事后检验。** [两档可达到的数量](bounds/count.py)将能同时得分的行记 b，仅快档、仅慢档分别为 x、y，冲突为 c。恰保留 m 条时，较弱档的正确数最多为 min(m, b+x+c, b+y+c, b+⌊(x+y+c)/2⌋, ⌊(m+b)/2⌋)。[另一实现](bounds/check.py)枚举分配冲突的方式，逐一核对 9,208 个保留量，另用短序列穷举发多、发空、弃用的全部组合。[送达复核](delay/check.py)以另一套逐行程序核对 416,662 个时点与延时组合。[疑点复核](quality/check.py)另按每个 UTC 分钟映射整日差异，核对 1,810 组逐秒成对边界。
- **已修正的测试假设。** 锁定前有一项训练隔离测试最初只预计去掉首个锚点。T+24 分钟的零量也落入 T+30 分钟候选的过去 15 分钟，因此影响两个锚点。已修正测试期望，训练规则未改。首触、报价和判据均按原记录保留。
- **复现实测。** 在 GitHub 另行检出 c851b57c，16 项单元测试通过，使用既有行情缓存，20 份离线输出、6 份训练和市场复核输出、3 份中文导出及读回文件，共 29 份与仓库内容逐字节一致。[本轮清单](review/replayed.txt) · [工作簿读回](review/check.json)。9 页工作簿还逐条核验 207 个改错例子、两档各 2,302 条、576 个月度分组和 1,810 个逐秒分组，无外链及公式。复算一致只说明步骤可重复。

## 提交定位

[预案](https://github.com/sin199/btc-v18/commit/48fb0de954e4dac02cdf98699f48262e06e49714) · [主结果独立复核](https://github.com/sin199/btc-v18/commit/46081089e1fcd53243f92cc74280ce638da063a6) · [保留数量](https://github.com/sin199/btc-v18/commit/0418328437b6a9864dddc896010d37e93af7c79c) · [逐秒结果](https://github.com/sin199/btc-v18/commit/38e18b050c2e1fd9b5e234a84fd44cf49ee729d1) · [图与表](https://github.com/sin199/btc-v18/commit/fc86dee919caf521679854535aeb83d825b0dead) · [数据疑点压力核验](https://github.com/sin199/btc-v18/commit/f59777ce49315fec243d592a49714ecba5337d6e)

所有比较均为历史研究。固定时点、历史计分和既有模型均已被研究过。没有使用其他项目的未开放验证资料，没有修改既有实验、V23、主分支、看板、Muse 或线上系统。
