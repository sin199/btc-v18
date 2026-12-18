# 复算与交接

本轮先完成 15 分钟观察的方向对照。用户随后明确实际观察在 30–60 分钟，后续以新窗口为准。这份短时结果只保留作对照。预案 13d2960，程序 3af117b，结果及追加约定 53dfebe，交叉核验及新增日历约定 2637904。固定依赖见 [requirements.txt](../../requirements.txt)，Python 3.12。从仓库根目录执行。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cd research/shared/v22-first
sha256sum --quiet -c INPUTS.sha256
(cd ../v22-exits && sha256sum --quiet -c INPUTS.sha256)
sha256sum --quiet -c SHA256SUMS
o=$(mktemp -d)
python study.py "$o/results"
python timing.py "$o/results" "$o/diagnostics"
python audit.py "$o/results" "$o/diagnostics" "$o/audit"
python forward22.py test
for dir in results diagnostics audit; do diff -qr "$dir" "$o/$dir"; done
```

本次使用新目录逐字节复跑通过。核验覆盖 1,471,680 个时点与口径组合，使用整数价格逐侧寻找首次到价时间，检验未来截断、40 折训练边界、逻辑回归一阶条件、模型快照重建和既有 D1 结果。两种算法共享原始数据。工作簿另用 XlsxWriter 3.2.9 生成和 openpyxl 3.1.5 回读，命令为 `python workbook.py "$o/book.xlsx"`，含 8,757 条三态判断及 2,404 条预警。浮点、压缩库和平台版本会影响文件字节。

## 价格与方向

- 以 2025-12-16 00:00 UTC 为 0，i 为五分钟开盘序号，T 为收盘毫秒时间。价格和旧方向读 [V22 第一轮](../v22-exits/REPRODUCE.md)。币安分钟开高低由公开压缩包提取，收盘、成交量及主动量与原存档完全核对。OKX 分钟成交聚合沿用 [W05](../w05-absorption/README.md)。两处有成交缺口的五分钟区间另取官方分钟价，交易量不补。末段补足 40 分钟结算数据。每所 528,520 根一分钟价格均按五分钟聚合核对。公开补足数据的 URL 与摘要在 [sources.csv](inputs/sources.csv)。
- OKX 有 8 个五分钟区间的量或顺序校验异常及最后 8 小时无可用主动量，合计 520 分钟。15 分钟特征遇缺失就观望，近段 107 个时点、早期 3 个时点受影响。相对成交强度、量差、反向收回等特征严格截至信号时间。重训跨度、门槛与分组见 [PLAN.md](PLAN.md)。早期模型段从第 95 天开始。追加诊断的 early 为全年近期之前的全部 D1。
- 各所逐条压缩表中 D1 为原方向，alert 为原预警，alert_available 区分没有档案和观望。price 为仅价格模型，flow 为加主动量的全时方向，three 为同一模型设置方向门槛后的多空观望，1、−1、0 对应多、空、观望。y 和敏感性结果为 1 先上、−1 先下、2 顺序不清、0 未触及。minute 是第几分钟触及，0 表示未触及。up_before、down_before 以基点记录首次到达前完整分钟的最大上下波动。无触及用完整窗口。
- 汇总表 side=0 为多空合计。single 每 20 分钟最多保留一次方向。后缀 same 指只在 three 发方向时比较，alerts 仅在既有预警时比较。alert_at 是按新模型有方向的时点取原预警。全年、早段、近期、合并区间分开列示，不能相加。成对检验按同一批时间成块重抽，两个交易所观察同一标的，结果相关。
- 可选联网重取用 `python download.py "$o/cache"` 和 `python pack.py "$o/cache" "$o/inputs"`，须有 curl。接口存档范围和格式可能变化。离线复算直接读取仓库的分钟补足数据。

## 冻结的短时追加检验

[原登记](FORWARD.md)只保留为短线研究对照。后续主研究窗口已变为 30–60 分钟。脚本无调度、无交易操作，不连接线上程序。离线 test 已对上两所各 737 个 D1 判断，smoke 对照了过去的公开端点与存档。未来数据尚未发生，不产生未来验证结果。若在完整窗口过后复核，在同一版本运行 `python forward22.py collect "$o/new"` 和 `python forward22.py score "$o/new" "$o/eval"`。
