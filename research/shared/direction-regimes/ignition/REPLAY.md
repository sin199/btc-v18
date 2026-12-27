# RG16 · 复算与交接

[中文结论](README.md) · [预案](PLAN.md) · [完整复算入口](suite.py) · [原始市场资料说明](../premium/REPLAY.md)

RG16 只是独立研究编号。上游两组方向 O 来自已发表模拟研究。H 整点和半点，P 为每小时第 07、22、37、52 分钟。两路分别维护原有触发逻辑，本次只改变哪些已有候选发出。没有读取未到公开时间的验证记录，没有依赖交易账户、私钥或实际推送。

## 一、复算命令

从独立研究分支检出。以下在 Linux x86-64、CPython 3.12 及[固定版本](../near/requirements.txt)上验证。使用仓库外的新目录存放结果。若分支后续有新工作，本次完整复算对应 [ebecf6d2](https://github.com/sin199/btc-v18/commit/ebecf6d2819929f15b714b22bfe974516870313e)，其后本轮仅增加说明和复算清单。

```bash
git clone --single-branch --branch research/premium-restart-5693647 \
  --depth 1 --no-tags --sparse https://github.com/sin199/btc-v18.git rg16
cd rg16
git sparse-checkout set research/shared/direction-regimes
cd research/shared/direction-regimes
work="$(mktemp -d)"
python3.12 -m venv "$work/env"
source "$work/env/bin/activate"
python3 -m pip install -r near/requirements.txt
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export MPLCONFIGDIR="$work/font-cache"
(cd ignition && for f in *.sha256; do sha256sum --quiet -c "$f" || exit 1; done)
python3 -m unittest discover -s ignition -t .
python3 -m ignition.suite "$work/offline"
(cd "$work/offline" && sha256sum --quiet -c verified.sha256)
```

默认离线重建 15 份结果，包括逐条方向及成本、六种取样规则、成对区间、逐秒延时、漏报、组内排序对照和历史状态恢复。使用仓库内锁定的方向与价格，不请求新行情。若要从市场档案重新生成历史输入、训练、核价及读回图表，可运行下列命令。已有 RG14 完整缓存时，指定其目录并跳过两条 premium.suite。第一次下载公开逐笔并解码需要大量磁盘、内存和带宽，参考[前置步骤](../premium/REPLAY.md)。不要提交缓存。

```bash
cache="$work/public"
export RG14_JOBS=3 CJK_DIR=/usr/share/fonts/opentype/noto
python3 -m premium.suite bars "$work/bars" --cache "$cache"
python3 -m premium.suite raw "$work/raw" --cache "$cache"
python3 -m ignition.suite "$work/full" --cache "$cache" --exports
(cd "$work/full" && sha256sum --quiet -c verified.sha256)
(cd ignition && sha256sum --quiet -c "$work/full/verified.sha256")
```

加上缓存复算 6 份，静态导出另有 3 份。每步按目录和文件内容逐字节比较，后续步骤读取核对过的锁定文件。图使用 Noto Sans CJK 的 Regular 和 Bold 字体。字体或压缩库版本不同可能导致二进制输出不同，若发生需保留差异另行核对。

## 二、时间隔离和价格口径

- [模型程序](gate.py)先读 [RG15 训练索引](../first_move/locked/training.csv.gz)，只取 2023.12 至 2026.11 的测试块所对应的训练行。每半年开始前四个自然月的各自候选时间网格独立训练，最新训练标签不晚于块开始前 24 小时。共 51,104 个原训练时点，6 个缺少完整有量历史，保留 51,098 个。历史测试到期后可以进入下一块训练。没有用 2026.12 及之后的行情。H、P 两个来源各 6 个半年块、两个不分方向的二分类目标，共 24 次拟合。严格提前和波动的标签均包含上涨与下跌，原有多空符号不作为新模型输入。候选取舍与原始多空一起在读取成绩之前锁定。
- [独立拟合核对](check_gate.py)从 2,849,760 根公开分钟线十进制解码，逐根构建训练与检查标签，使用牛顿法另解。最大输入误差约 1.10×10⁻¹²，参数差约 1.52×10⁻⁷，线性分放大 10⁸ 后整数最大差 40。每个候选的排名计数及 10,320 项筛选决定均与[锁定记录](locked/states.csv.gz)一致。[拟合核对结果](check_gate.json)
- [模拟计分](score.py)和[独立核价](check_market.py)对照在 RG14 逐笔缓存重新提取的 3,440 组到达、终点与首触。184 组跨资金费，六个对照共 20,640 个方向标签。价格按 0.01 USDT 存放，工作簿已换回 USDT。方向没有平局加分，费用按两端实际名义计。净基点、毛基点和资金费等计算最大差小于 6×10⁻¹² 基点。[核价记录](market_check.json)
- [另行汇总](check_counts.py)独立按到达时间区间匹配波段，将抽样月份转为重复次数权重，重算每个分母和每次最强对照，复核 72 个总计与分侧、432 个月度分组、194 个来源与去向、144 个波段分组、2,172 个整秒结果、6 项成对差及最终判定。[核对结果](count_check.json)
- [排序检查](ranking/check.py)按原方向、来源和 UTC 月逐对枚举，另从原始判断和价格路径生成目标。1,728 个分层组合、720 个统计分组和 144 个整月抽样分布核对一致。每项配对会重复使用候选，不作独立次数解释。[独立记录](ranking/check.json)
- [按候选逐条恢复](recovery/stream.py)按候选先后只接收该时点的十项已知特征。恢复时需要两组历史特征，不能只存保留项。跨半年时要用新权重重算过去 120 天的相对排名。函数拒绝重复或逆序、早到、训练跨界和过期权重。[另一程序](recovery/check.py)直接从每个时点之前的候选前缀逐个核对 6,880 个状态。该模拟从既有候选起算，没有验证真实网络送达、原始候选源中断或实际下单。
- [工作簿读回](review/check.py)核对 9 页、1,720 条候选、6,880 个起终价格单元及统计表，无外链或公式。[检查结果](review/check.json)和[重建文件摘要](review/replayed.txt)可独立下载。

## 三、发布与核验

[预案](https://github.com/sin199/btc-v18/commit/13abdeb143da3e8d5671a0636eb86e8a049d7162) · [实现](https://github.com/sin199/btc-v18/commit/32d6d8c96e89692a7a01c6d882d816c9f56cfa33) · [锁定](https://github.com/sin199/btc-v18/commit/cea0ccfbf67d7055e93c5d3ebebcee4449a56cd2) · [拟合复核](https://github.com/sin199/btc-v18/commit/5a83de2632b1cb5ae1b6a5859d0bc866e475b612) · [主结果](https://github.com/sin199/btc-v18/commit/0e946fce1a3b5fc404dd6d7877df0b1b29c2a52a) · [核价和计数](https://github.com/sin199/btc-v18/commit/1d530411fafed9ee6f9889f5d79656d1ac8967b7) · [排序复核](https://github.com/sin199/btc-v18/commit/1aca996d6c8cfdc29b20ae58bf15c5f46ab6214f) · [重启复核](https://github.com/sin199/btc-v18/commit/cf0850f90577b475beebfe102a52cf5a0a3c9c5a)

另从 GitHub 检出 ebecf6d2，12 项单元测试通过。从已核验的公开行情缓存复算，24 份独立产物均逐字节一致。没有再次下载全部日包。历史曾多次研究，复算只验证结果可重复。预案以外的排序和故障模拟不改变主结果。
