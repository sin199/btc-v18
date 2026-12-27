# 在另一台机器复核

全部命令针对这份历史研究。无需币安账户、API 密钥、在线信号服务、计划任务或工作区专有目录。脚本不会写入 Git 仓库里的原实验结果。默认核对压缩文件和表格的字节一致性。

## 先用已提交的证据复算

从 Linux 环境运行。示例使用 Git、Bash、GNU coreutils、diffutils、CPython 3.12.14 及[固定依赖](requirements.txt)。本目录依赖同一提交中 direction-regimes 下的 spot、depth、phase 等公开资料，检出该父目录即可。复算的输出目录必须不存在。

```bash
git clone --depth 1 --single-branch --no-tags --sparse --branch research/near-book-51e5798 https://github.com/sin199/btc-v18.git btc-research
cd btc-research
git sparse-checkout set research/shared/direction-regimes
git rev-parse HEAD
cd research/shared/direction-regimes
work=$(mktemp -d)
python3 -m venv "$work/venv"
source "$work/venv/bin/activate"
python3 -m pip install -r near/requirements.txt
bash near/replay.sh quick "$work/offline"
```

[复算脚本](replay.sh)先检查 near 下全部 SHA-256 清单，运行单元测试，从输入表重拟合，按时间顺序重放历史分位数和冷却。随后对比原锁定判断、各费用和延迟下的计分、整月或整周抽样、另一实现的重新计数、理论上限和静态 Excel 导出。quick 模式在装好依赖之后不联网。输出复现结果和 MATCH 行才可视为通过。换 CPU 架构、浮点库、zlib、Python 或表格软件包时若仅字节不同，也会中断，需要另查实际差异。

## 从原始行情核对

另需 curl、可执行本机编译文件的文件系统、支持 C++17 的 g++，以及到 data.binance.vision 的 HTTPS 连接。数据均有原包 SHA-256，交易日根据已锁清单决定。新缓存首次执行会下载大量公开数据，679 份逐笔日包合计约 17.86 GB，另有 K 线、深度、标记价格和资金费。缓存按时段合并，只保留选定秒数、摘要和较小的基础输入。避免在互不信任的写入者之间共用缓存。可设置 NEAR_JOBS 为 1 至 4。

```bash
export NEAR_JOBS=3
bash near/replay.sh source "$work/from-source" "$work/cache"
```

source 模式包含 quick。它核验 2026 年 10 月 8 日深度日包的缺失状态，再从分钟线和深度快照重建输入。C++ 解码日成交包，另一套 Python 程序从日内 UTC 秒重建每次收到的起终点、触线、资金费和送达状态。按时间键核对了 [2026 年 6 月的标记价缺口](MARK_GAP.md)和[2024 年 7 月的成交量差异](price/discrepancy/README.md)。历史源发生修订或补上缺日会触发显式检查，请记录新版本并另做比较。

```bash
bash near/replay.sh double "$work/two-decoders" "$work/cache"
```

double 包含上述全部步骤，再以独立 Python 解码器重取逐笔日包、逐行读取、重建所选秒的 14 个字段并检查数组摘要。若缓存里已经有复核成功记录，会先逐项核对后复用。要从零重读两次，用全新的缓存目录，逐笔日包网络传输量约 35.73 GB。无需反复下载相同的原始数据来运行 quick。

## 输出与差异说明

- [半年原始记录](rollup.csv)与[第二次记录](readback.csv)及[30 个月原始记录](price/rollup.csv)与[第二次记录](price/readback.csv)的同名字段可以直接比较。每天的逐笔摘要和选定秒数组摘要是两个不同字段。原包和补充数据来源在 [sources.csv](sources.csv)、[trades.csv](trades.csv)、[price/inputs/archives.csv](price/inputs/archives.csv) 和 [price/trades.csv](price/trades.csv)。
- 各子目录的时间戳均为 UTC 毫秒，lag 和 reserve 为秒。报价表的 entry、end 以每 BTC 的百分之一 USDT 表示，净收益为基点。多个控制组重复使用同一时点，总表及情景的行数不能当成独立提醒数。
- 本轮工程复算遇到过两次目录比较中断。第一处把人工撰写的 README.md 和自动生成的行情文件一起比较，后改为该目录只排除说明文档，说明文档仍受单独摘要保护。第二处是 gzip 头原来保存 states13.csv，复算用 states.csv，解压后逐字节一致。已按最初压缩文件名生成并保留原表。[当时的复算版本](https://github.com/sin199/btc-v18/commit/d5dc03567d92e4d0c76ccc0166a8acb27ad73f59) · [修订脚本](https://github.com/sin199/btc-v18/commit/2acf5065f753f6a3bd431e2ae4ca89909fe44d4a)
- 另可生成[手机阅读图](review/monthly.png)。图形使用 Noto Sans CJK 字体，设置 CJK_DIR 指向含 NotoSansCJK-Regular.ttc 和 NotoSansCJK-Bold.ttc 的目录。执行 `python3 -m near.review.chart "$work/monthly.png"`。预生成的图和 [Excel](review/BTC-research.xlsx) 可直接阅读。

## 本轮复算记录

从 GitHub 独立检出的[复算版本](https://github.com/sin199/btc-v18/commit/2acf5065f753f6a3bd431e2ae4ca89909fe44d4a)在新输出目录中通过 46 项测试，quick、source、double 三阶段全部返回 MATCH。[复算摘要](review/reproduction.json)记录了实际版本和三行输出。复算复用了本轮核验过的行情缓存和两套解码记录，覆盖半年窗口 168 天、30 个月窗口 511 天。两套程序此前分别获取并解码日包，独立检出后没有再次下载全部日包。复算证明这批输入下的结果可以重建，不增加新的市场样本。
