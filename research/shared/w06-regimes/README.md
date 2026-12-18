# W06 · 复算与交接

[研究报告](report.md) · [冻结预案](plan.md) · [原始机会配对](results/paired.csv) · [漏报交互复核](review.html) · [封存记录](publication.md)

主预案 dc73ea1，封存 86c2040，历史实现 f273605，主结果及独立审计 9955cda，事后诊断和时点附加预案 d002b9e，附加结果 67a34d9，复核页 1f3f5bc，封存结算 1d14742。所有文件仅在研究目录，未接入线上。下载单个 review.html 可离线查看两所主段的 515 个事件，切换市场、异动方向、提前要求和原提醒分类。表内时间为五分钟收盘，日期采用 UTC。

## 离线复算

在 research/shared 的完整仓库根目录，建议 Linux、Python 3.12、GNU coreutils。安装 `python -m pip install -r research/requirements.txt`，保留断言。首次建环境需要获取依赖，之后以下复算不访问网络。不要覆盖仓库归档。浮点库及 gzip 版本差异可能使字节比较不同。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
w=research/shared/w06-regimes
o=$(mktemp -d)
echo "$o"
(cd "$w" && for f in INPUTS.sha256 SHADOW.sha256 HISTORY.sha256 DIAGNOSTICS.sha256 TIMING.sha256 REVIEW.sha256 PUBLIC.sha256 SHA256SUMS; do sha256sum -c --quiet "$f"; done)
python "$w/seal.py"
python "$w/settle06.py" --output "$o/settlement.csv"
cmp "$w/settlement.csv" "$o/settlement.csv"
python "$w/publication06.py" --output "$o/revisions.csv"
cmp "$w/revisions.csv" "$o/revisions.csv"
python "$w/replay06.py" --output "$o/results"
diff -rq "$w/results" "$o/results"
python "$w/verify06.py" "$o/results" --output "$o/audit"
diff -rq "$w/audit" "$o/audit"
python "$w/diagnose06.py" "$o/results" --output "$o/diagnostics"
diff -rq "$w/diagnostics" "$o/diagnostics"
python "$w/timing06.py" --output "$o/timing"
diff -rq "$w/timing" "$o/timing"
python "$w/build_review.py" --output "$o/review.html"
cmp "$w/review.html" "$o/review.html"
```

可选界面测试另需 Playwright Python 包与可执行的 Chromium，执行 `python "$w/test_review.py" "$o/review.html"`。不需要服务或账户。验证时浏览器离线，检查两种命中口径、两个交易所、方向筛选、分类与记录切换，以及浅色宽屏和深色窄屏。

## 文件说明

- inputs06.py 调用 W05 的校验链，读 W01–W05 及更早年度归档。币安 BTCUSDT 与 OKX BTC-USDT-SWAP 各自按时间戳对齐五分钟 OHLCV 和成交。tail.csv 仅补 12 月 17 日 16–24 UTC，OKX 合约量按每张 0.01 BTC 换算。八根主动量缺测沿用校验失败掩码。design06.py 只在训练行访问未来标签。0 表示观望，+1 多，−1 空。i 是从 2025-12-16 00:00 UTC 起算的五分钟开盘行，发信时刻为起点加 (i+1) × 300 秒。seg 为 30 日段首的日号。state 0、1、2 分别是震荡、趋势、高波动。
- results/decisions.csv.gz 保留所有时点和缺测标记、模型分数、原动作和候选动作。Mu 为预计有符号涨幅 bp，Mu3 用 15 分钟到期。fits 每日记录两种期限的训练截止、各组样本数、收缩因子和回退。Pool / State 为强制方向，Net 后缀表示经过预计正净值过滤。Scale 用统一方向乘分状态幅度，Tilt 反之。Guard 和 OldGuard 在 StateNet 上过滤超范围。OriginalNet 只允许原方向。Lag 将成交特征后移一根，OwnLag 和 Cross 共用可用行，缺跨所历史时都退回 State。严禁把高波动样本中任一子组的回看表现用作筛选。
- summary 按市场、阶段、方法和多空汇总。stress 的三种延迟与四组费滑不改变原动作。alerts 与 events 分开保存，事件匹配按首次符合的未占用提醒，reason 记录提前要求。selection 的收益累加只用于同机会比较，漏掉盈利与避免亏损按各方法不过滤时的方向反算，随机对照在同段同方向内保留等量。magnitude 的 aligned 限制在 W05 同时有预测的行，full 为 W06 全段。short 是固定原提醒的短期逐笔，horizons 的 ready 仅检查逐时点预测能力。
- [审计](audit/checks.csv)逐日核验训练边界，每个段首日用 SVD 重解带权岭回归。逐阶段扰动本所未来和对方当根及未来，截断输入重算，复核事件、资金费、成本压力与配对区间。审计脚本初版错误假设所有日都有有效行，且读取含空值的布尔列后未转换类型，已修复。模型输出未更改，重跑一致。
- [诊断](diagnostics.md)只读既有结果，重算日集中度、增量归因、事后最大匹配和条件误差。calibration.csv.gz 的 accuracy 从延迟入场开始。timing06.py 另用 W03 的路径口径复原 Neutral，核算 [Daily98](timing-plan.md)。extra 对齐 W06 两日。两类分析均属主检验之后的探索。
- feeds.py、seal.py 和 settle06.py 的采集选项仅供溯源。refresh.py、probe.py 是本次单次定点采样代码，没有常驻任务。复算请直接使用封存内容，不重取历史版本。
