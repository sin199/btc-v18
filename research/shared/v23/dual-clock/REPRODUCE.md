# 复算与交接

从本研究分支进入 `research/shared/v23/dual-clock`。基于 b82350b，与上游使用完全相同的交易所历史切片。使用 Python 3.12，NumPy 2.3.5、pandas 2.2.3、SciPy 1.17.0、scikit-learn 1.8.0。保留 Python 断言。以下为历史重放，输入和输出不涉及账户或推送。

## 清单、分钟与成交

每个输出目录须新建，脚本不会覆盖旧清单。以下按阶段复算后与发布文件逐个比较。下游总是读取仓库内已校验的冻结清单。每个步骤使用相同历史，独立代码只检验实现一致性。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
for f in *.sha256; do sha256sum --quiet -c "$f"; done
d=$(mktemp -d)
python -B test_dual.py
python -B ../frequency20/test_receipt.py
python -B dual.py "$d/locked"
diff -rq locked "$d/locked"
python -B balance.py "$d/supplement"
diff -rq supplement "$d/supplement"
python -B minute.py "$d/proxy"
python -B diagnose.py "$d/diagnostics"
python -B lead.py "$d/lead.csv"
python -B audit_clock.py "$d/verified"
python -B audit_minute.py "$d/proxy_checked.csv"
python -B grade.py "$d/results"
diff -rq results "$d/results"
python -B audit_prints.py "$d/print_checks.csv"
for f in proxy diagnostics lead.csv verified proxy_checked.csv print_checks.csv; do diff -rq "$f" "$d/$f"; done
```

* [行情来源与上游校验](../frequency20/REPRODUCE.md)和[数据处理过程](../oi-selection/README.md)保留每段的追溯路径。主方法直接用原始行情适配器。有效性数组的第 j 项覆盖 j 到 j+12，筛选只可用 j−13 和 j−12 两项。标签和分钟评价才读取 j 本身。独立复核从成交量和已知分钟异常记录重建完整有效性序列。前 13 根和当前根必须有效，前区间与当前振幅必须大于零。
* 训练的两个窗口分别从 2022-09-18、2023-09-18 起算，第二个仅取前 180 天，按整段预先保留尾部一小时隔离。后 180 天无训练标签，初次打分只需其中最后 90 个完整日。每个测试段的 year 是起测代号，1222 指 2026-12-16 至 22 日。side 的 1 为多，−1 为空，0 只用于合计。所有滚动日期按五分钟开盘 UTC 日期归属，午夜收盘归前日，研究空档跳过。
* [候选及阈值](locked/candidates.csv.gz)里的 score 是模型排序分数，不能理解为实测成功概率。dual、R、C 为两路竞争、单独反转及单独延续的三个布尔选中标记。每份清单最多每侧每天一次，距上一条发出至少 30 分钟。R 和 C 的单路结果不能相加。四个新增特征为突破向最后两分钟收盘间收益、最后五根一分钟收盘越界比例、有符号五分钟位移相对分钟路径长度、前一小时十二根五分钟收盘落在靠突破边缘四分之一区域的比例。路径起点为上一根五分钟收盘，长度为零时效率取零。
* [逐笔成交来源](prints/sources.csv)与[相邻成交](prints/prints.csv)只覆盖本轮双路和分路排名去重后的请求，旧 price20 独有时点仍从 frequency20 两个成交表读取。每个端点记录 UTC 毫秒、聚合交易编号和价格整数（除以 10000 得到 USDT）。首笔和前一笔编号必须相邻。方向按 15 分钟后参考价与首价相比，平价和无法核价不记正确。gross 为带方向基点，fund 为期间资金费支出，net 和 stress 各自为 gross 减 fund 再减单边成本乘以（1＋末价/首价）。合约资金支出按首笔之后、末笔及之前的资金事件折算。标记价缺失时沿用上游同时段收盘估算。公开价格不含个人成交质量。
* [分钟表](proxy/summary.csv)里 hit5、right、hit30 依次对应三个观察窗口。first_right 和 first_wrong 按 30 分钟内相对代理开盘首次触碰 20 bp 的一侧判定，ambiguous 表示同分钟触及两侧，quiet 表示均未触及。matched 是按候选的交易所、形态、方向及段内 90 天匹配数量后的随机期望。漏报以该方法候选池为界，同一市场波动可触发多个形态。[提前量](lead.csv)里 moved 是代理开盘前已走出 20 bp，room 是同侧先到且留够五分钟，strict 还要求未提前走出，joint 再要求 15 分钟同向。详情见[口径](LEAD.md)。
* [分组归因](diagnostics/cells.csv)仅对反转候选，位序见[补充登记](DIAGNOSIS.md)。独立审计对照两端清单、核对全部表内的分子分母和差值。独立代码不承担重新选择新参数的工作。

## 可选的官方原始日档重取

归档较大，需要 curl 与足够内存。只缓存目标时点的相邻成交和来源摘要。使用空缓存逐日下载官方 ZIP 和 CHECKSUM，按 SHA-256、CSV 与字节检索双重核实。本轮完全覆盖的旧时点日复用上游已验数据。要再从网络复查旧日档，可另外执行[旧版联网核验](../frequency20/REPRODUCE.md)。

```bash
python -B ticks.py "$d/cache" "$d/prints"
diff -rq prints "$d/prints"
```

## 同条提醒的延迟敏感性

在本目录依次执行下面两行。该表补充比较 15 和 89 秒模拟送达，两个观察端点同时平移 74 秒，不能归结为纯粹的入场价差。只比较同一套名单内的配对，不改变计分规则。correct_both 是两种延迟都正确，另外两列只在各自延迟下正确，neither 两次都未判对，missing 至少一个窗口缺价。

```bash
python -B latency.py "$d/latency.csv"
diff -q latency.csv "$d/latency.csv"
```
