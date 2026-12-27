# RG14 复算入口

复算只读取项目内研究文件以及币安公开历史行情。没有账户依赖。程序不修改仓库内证据。运行目录是 `research/shared/direction-regimes`，所有新产物写到仓库外部的全新目录。独立核验入口在[复算总入口](suite.py)和[分阶段程序](replay.py)。下游程序只读随提交固定的上游结果，脚本先逐字节比对新生成的相应阶段，遇差异立即中断。

## 一、离线复算名单和计分

先检出这条实验分支。已持有这条分支时可直接从依赖安装开始。以下用 Bash、Linux x86-64、CPython 3.12、GNU C++17 和[已记录版本](../near/requirements.txt)。为减少机器间末位差异，限制数值库使用一个线程。

```bash
git clone --single-branch --branch research/premium-restart-5693647 \
  --depth 1 --no-tags --sparse https://github.com/sin199/btc-v18.git rg14-replay
cd rg14-replay
git sparse-checkout set research/shared/direction-regimes
cd research/shared/direction-regimes
work="$(mktemp -d)"
python3.12 -m venv "$work/env"
source "$work/env/bin/activate"
python3 -m pip install -r near/requirements.txt
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export RG14_JOBS=3 MPLCONFIGDIR="$work/font-cache"
(cd premium && for manifest in *.sha256; do sha256sum --quiet -c "$manifest" || exit 1; done)
python3 -m unittest discover -s premium -t .
python3 -m premium.suite quick "$work/quick"
```

quick 使用锁定的输入特征和训练标签重新拟合，再使用锁定的真实逐笔参考价格重算。包括基础与补发两类时钟、两档延迟、成本、波段、改判去向、首触、按月重抽和目标缺口。还会独立核实计数边界，以及按已发布的逐秒市场表重算首触稳定性。无需从网络重复获取行情。可直接在提交内查看 `*.csv.gz`，时间列 t 为 UTC 毫秒，逐笔原价的单位为 0.01 USDT，净变动单位为基点。

## 二、从官方档案复算

全新缓存需要下载数十 GB，官方日包按日处理，只长期保留指定区间的每秒摘要。并发由 RG14_JOBS 控制，范围为 1–4。单个流式读取的月度逐笔压缩包校验后在内存展开，运行机需要足够内存。不要把原始 ZIP、缓存、凭据、日志、机器路径提交到仓库。网络中断时可复用已核实缓存，另给新的输出目录。

```bash
cache="$work/public"
python3 -m premium.suite bars "$work/bars" --cache "$cache"
python3 -m premium.suite raw "$work/raw" --cache "$cache"
```

- bars 读取 260 份月包，重建训练标签、特征、分钟参考、两套时钟和旧 H 对照。H 使用 [592 份历史解码记录](../spot/prints/rollup.csv)的永续部分。已有缓存时复核，空缓存从相应日包解码。旧版入口差异见 [H 读回说明](pace/CHECK.md)。
- raw 读取已登记的 1,241 份 BTCUSDT 永续逐笔日包，按交易日和官方摘要核对。首次生成每份秒记录时用 C++ 和十进制两套解码器分别验证，同日重叠区间先去重。重新生成所有取价、波段、费用、首触对账、月包差异表和全日笔数核对表，包括旧 H 对照的 36 个完整分钟。对异常月使用[独立分日程序](gaps/partition.py)。[严格读取器曾中止](gaps/ORDER.md)，旧记录保留。
- 已有缓存时，新一轮只重核数组和档案的摘要、时间、覆盖与价格，未重新下载或解压全部日包。若要从头解码，请用新缓存。行情方若更改归档，应另记新修订，不能覆盖现有摘要。
- arrival 逐秒计算 T+180 至 T+360。核验程序独立查找毫秒级起止价，按长度为 2 的幂次的区间最高、最低搜索最早触及。比较全量路径，181 个接收时刻仍只算一条提醒。

## 三、静态研究资料

```bash
export CJK_DIR=/usr/share/fonts/opentype/noto
python3 -m premium.suite export "$work/exports"
```

图使用 NotoSansCJK-Regular.ttc 和 NotoSansCJK-Bold.ttc。字体、Matplotlib 或底层压缩库不同可能导致图像或压缩文件的字节差异，遇到差异应保留两份文件进一步检查。复核表用 openpyxl 重新打开工作簿，根据两份原始报价表逐条检查方向、时间、单位、价格、费用、首触、月度及主表。原始报告不依赖任何外链、公式、VBA 或在线服务。

各模式完整成功时打印 `VERIFIED` 与文件计数，输出目录中还有 `compared.txt`。可以把前三个模式和静态导出合并成一条 `python3 -m premium.suite all "$work/all" --cache "$cache"`。该命令包含上文的独立计数验证、整日核对和逐秒检查。
