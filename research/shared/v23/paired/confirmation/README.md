# V23 · 三个模型共用一笔起点

[预案](PLAN.md) · [冻结实现](https://github.com/sin199/btc-v18/commit/a9912139617555eeca71896c8ac2f167291a9c57) · [原件](https://github.com/sin199/btc-v18/tree/research/v23-confirm-34740a5/research/shared/v23/paired/confirmation/window)

北京时间 2026-12-25 09:10 至 13:05 的 48 个 OKX 收盘，晚于[第一批](../README.md)全部预定到期时间。D1、D2、D3 固定不变。等待三组方向都算好再取一笔最新成交，三版本从同一毫秒和价格起算，分别验证 30、45、60 分钟。各个期限重叠，只报这段的实际结果。此前的漏发不由此段补齐。

## 48 组均已核验

北京时间 2026-12-25 14:05 后结束。48 份签发记录均在各自首次到期前取得第一版提交、Git 远端回读和 HTTP 日期。最短回读余量为 485.660 秒。漏发 0 组，各期限缺测均为 0。实际涨跌只看签发毫秒加相应期限后，在同所永续合约上的第一笔成交。

| 期限 | D1 | D2 | D3 | 固定涨 | 固定跌 | 顺势一小时 | 逆势一小时 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 30 分钟 | 27/48（56.25%） | 26/48（54.17%） | 19/48（39.58%） | 26 | 22 | 19 | 29 |
| 45 分钟 | 28/48（58.33%） | 32/48（66.67%） | 23/48（47.92%） | 29 | 19 | 22 | 26 |
| 60 分钟 | 27/48（56.25%） | 31/48（64.58%） | 20/48（41.67%） | 27 | 21 | 20 | 28 |

**D3 未通过复核。** 在 60 分钟主项，D3 相对 D2 改对 4 次、改错 15 次。在前后两个两小时段 D3 分别对 10/24 和 10/24，D2 分别对 13/24 和 18/24。D3 在 27 次真正上涨中识别 10 次，21 次下跌中识别 10 次。D1 在同期限判跌 42 次，D2 判跌 30 次，D3 判跌 27 次。方向分配更均匀，准确率却下降了。

[30 分钟后续核查](../comparison/report/short/summary.csv)中，副批最后 56 组 D3 判对 40 次，比最强对照多对 1 次。到次日 48 组，同一版本只判对 19 次，比最强对照少对 10 次。领先没有在两段保持。非重叠抽查中，D3 在次日 30、45、60 分钟各对 2/7、2/5、1/4。重叠和样本规模限制了结论，不能据此改用另一个版本或简单反向。

[签发与成交原件](https://github.com/sin199/btc-v18/tree/57b3d897d94367a89a45949146cbef58ee93db63/research/shared/v23/paired/confirmation/window) · [逐条计分](report/results/paired.csv) · [分段和各侧正确数](report/results/summary.json) · [先后时间记录](report/publication.csv) · [独立核算](report/audit.json)

## 复算步骤

以下命令在 research/shared 的本目录运行，用于全部证据落盘后的只读复算。依赖与[第一批复算](../REPRODUCE.md)一致。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
tmp=$(mktemp -d)
git fetch origin refs/heads/research/v23-confirm-34740a5
git worktree add --detach "$tmp/proof" FETCH_HEAD
f="$tmp/proof/research/shared/v23/paired/confirmation/window"
sha256sum --quiet -c LOCK.sha256 SCORING.sha256
(cd .. && sha256sum --quiet -c LOCK.sha256 SCORING.sha256)
(cd ../d3 && sha256sum --quiet -c LOCK.sha256 SCORING.sha256)
python -B -m unittest -q
python -B capture.py check "$f"
python -B verify.py git "$f" --csv "$tmp/publication.csv"
python -B verify.py events "$f"
python -B verify.py verify "$f"
python -B result.py "$f" "$tmp/publication.csv" --replay --out "$tmp/results"
python -B audit_common.py "$f" "$tmp/publication.csv" "$tmp/results"
git worktree remove "$tmp/proof"
```

核对程序独立从原件读取方向、分数与十进制价格，检查两笔成交跨越到期毫秒且编号相邻、原件与首次提交一致、到期之前回读、同一时点三种方向都已存在。两个固定两小时段分别统计，改对指 D2 错且 D3 对，改错反之。仅有两个分段不足以估计稳定胜率。复核失败也不改旧模型或改判。
