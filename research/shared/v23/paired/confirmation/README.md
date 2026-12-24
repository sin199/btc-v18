# V23 · 三个模型共用一笔起点

[预案](PLAN.md) · [冻结实现](https://github.com/sin199/btc-v18/commit/a9912139617555eeca71896c8ac2f167291a9c57) · [原件](https://github.com/sin199/btc-v18/tree/research/v23-confirm-34740a5/research/shared/v23/paired/confirmation/window)

北京时间 2026-12-25 09:10 至 13:05 的 48 个 OKX 收盘，晚于[第一批](../README.md)全部预定到期时间。D1、D2、D3 固定不变。等待三组方向都算好再取一笔最新成交，三版本从同一毫秒和价格起算，分别验证 30、45、60 分钟。各个期限重叠，只报这段的实际结果。此前的漏发不由此段补齐。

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
