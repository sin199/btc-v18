# 完整性复核与补充时延实验的复现方法

[基础复算](../REPLAY.md)分成 bars、raw、quick 和 export 四组。以下还覆盖[接收时间容差](../arrival/buffer/SCOPE.md)，它是独立于主评分的事后边界，不回头修改原四组工作。所有命令从 `research/shared/direction-regimes` 运行，Bash 变量 work 仍指向上述基础复算用的外部目录。

## 离线单独复算时间上限

```bash
python3 -m premium.arrival.buffer.count "$work/widths"
python3 -m premium.arrival.buffer.check "$work/widths-check.json"
for f in bounds.csv widths.csv.gz
do
  cmp "$work/widths/$f" "premium/arrival/buffer/results/$f" || exit 1
done
cmp "$work/widths-check.json" premium/arrival/buffer/check.json
```

第一个程序从[已核价的判断](../first/results/states.csv.gz)恢复发出的时间和方向。第二个程序重新读取[原始时钟](../locked/selected.csv)、[合并清单](../pace/merged.csv)和[旧预警](../../tape/locked/inputs.csv)，用另一种连续段算法复核。两者共用[逐秒市场表](../arrival/grid.csv.gz)，该表另外从日包以两种越界搜索分别重建。

## 汇合全部复算结果

```bash
set -e
python3 -m premium.files pin "$work/premium-list.csv"
python3 -m premium.review.release "$work/verified" "$work/premium-list.csv" \
  "$work/bars" "$work/quick" "$work/raw" "$work/exports"
cmp "$work/verified/reproduction.json" premium/review/reproduction.json
```

第二条命令也可将四个目录改为只给一个已运行完整 suite all 的目录。程序重新读取各组新生成的实际文件，核对每个路径、摘要和完整集合，再自动重跑时间上限。组间重复文件只算一次。新增的汇总文件 `reproduction.json` 自身不纳入其索引，以免自引用。执行后可在本地的 `verified/compared.txt` 查看逐文件校验记录。

官方月包的公开 SHA-256 清单需要联网重取。已核实的本地市场缓存不需要再次下载所有逐笔文件。从缓存重放能查出结果差异，不能排除同一交易所归档本身的遗漏。重新执行时如摘要不符，应将新版本留在外部目录并记录差异原因。不要改写已发表的校验表或历史失败记录。
