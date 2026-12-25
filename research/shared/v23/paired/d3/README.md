# V23 D3 · 持续涨跌修正的前瞻副批

[登记方案 6be2c33](https://github.com/sin199/btc-v18/commit/6be2c33cf0710ca2a34f5b792336aa89ad94998f) · [冻结实现 220fc36](https://github.com/sin199/btc-v18/commit/220fc3664fa2d9ca450785d43445f3f028a61973) · [计分 f516333](https://github.com/sin199/btc-v18/commit/f51633392cd01ffdd0c0046a53593ccddb99cdc1) · [独立账本](https://github.com/sin199/btc-v18/tree/research/v23-d3-ledger-6be2c33/research/shared/v23/paired/d3/window)

原始 D2 的逻辑分在涨跌镜像下对称，却仍可能反复逆势。D3 用原训练档案的 104832 组输入扣除七个尺度近期涨跌对分数的线性投影。相邻两小时同向时，加入强度较小的那个小时的趋势信息。三组持续项权重约为 0.11277、0.10868、0.11355。计算不用这轮结果做标签。分数阈值为零，不报伪精确的概率。是否更准只看随后签发并核验的方向。

D3 启动前已经看过部分主批结果，两个窗口共用市场，不能累加。副批从北京时间 2026-12-24 14:20 至 12-25 08:05，按 214 个预定位置报告。开始的八个位置在环境中断期间没有原件。首份有效原件在 15:00:04.503 写入，引用同收盘主批 15:00:03.879 的输入，再请求成交，仍取得同一笔，价格 47609.6。两种时钟分别核验。[采集缺口和存证说明](../EVIDENCE.md)

## 206 组前瞻结果

所有有效原件均在首次到期前取得 Git 提交、远端回读和 HTTP 日期。206 组共 618 项终点全部核到。三版本按同一份 D3 原件的签发毫秒、同一笔起点和终点计算。

| 期限 | D1 对 | D2 对 | D3 对 | D3 准确率 | 固定涨 | 固定跌 | 顺势一小时 | 逆势一小时 | D3 非重叠抽查 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 30 分钟 | 97 | 95 | 137/206 | 66.50% | 121 | 85 | 122 | 84 | 20/30 |
| 45 分钟 | 94 | 90 | 133/206 | 64.56% | 132 | 74 | 119 | 87 | 13/21 |
| 60 分钟 | 88 | 85 | 122/206 | 59.22% | 142 | 64 | 125 | 81 | 9/16 |

**60 分钟主项未达到预设改善条件。** D3 相对 D2 改对 69 次，改错 32 次，但比顺势少对 3 次，比固定涨少对 20 次。按两小时分块，差值描述区间为 −2.94 至 +40.78 个百分点。D3 共判涨 106 次、判跌 100 次，实际涨 142 次判对 82 次，实际跌 64 次判对 40 次。减少了偏空，仍未显示出可靠的 60 分钟优势。

30 分钟比同批最强简单对照多对 15 次，45 分钟仅多对 1 次。观察到 30 分钟的一段领先后曾[预先划出后续时点](../comparison/SHORT.md)，最后 56 组里 D3 对 40 组，D1 对 39 组。非重叠抽查 D3 对 7/8。该段已经计入上表，不额外计数。[另一个时段](../confirmation/README.md)在主副批全部终点过后才起算。

[成交证据](https://github.com/sin199/btc-v18/tree/ea460b6a2fc1d17e1186fd618d77bea6b46920a5/research/shared/v23/paired/d3/window) · [逐条结果](report/results/paired.csv) · [分组与区间](report/results/summary.json) · [存证核查](report/publication.csv) · [独立审计](report/audit.json)

## 独立复算

从 research/shared 的本目录运行。需要完整的 Git 历史，依赖与[主批](../REPRODUCE.md)一致。先检验每份原件与冻结参数的一致性，再逐条核查证据。行情只以当时保存的原件为准。以下命令用于结算完成后的只读复查。

```bash
set -eu
tmp=$(mktemp -d)
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
git fetch origin refs/heads/research/v23-d2-ledger-118cb2b
git worktree add --detach "$tmp/base" FETCH_HEAD
git fetch origin refs/heads/research/v23-d3-ledger-6be2c33
git worktree add --detach "$tmp/other" FETCH_HEAD
a="$tmp/base/research/shared/v23/paired/window"
b="$tmp/other/research/shared/v23/paired/d3/window"
sha256sum -c --quiet LOCK.sha256 SCORING.sha256
(cd .. && sha256sum -c --quiet LOCK.sha256 SCORING.sha256)
python -B -m unittest -q
python -B candidate.py "$tmp/projection.json"
cmp projection.json "$tmp/projection.json"
python -B follow.py check "$a" "$b"
python -B verify.py git "$a" "$b" --csv "$tmp/publication.csv"
python -B verify.py verify "$a" "$b"
python -B verify.py events "$a" "$b"
python -B scoring.py "$a" "$b" --replay --out "$tmp/results"
python -B recheck.py "$a" "$b" "$tmp/results"
python -B ../publication_windows.py "$tmp/results/paired.csv" "$tmp/publication.csv" "$tmp/sensitivity.csv"
git worktree remove "$tmp/base"
git worktree remove "$tmp/other"
```

模型复算只用于核查签发方向、连续输入和分解项。不同 BLAS、CPU 或版本可能使投影末位出现浮点差异。Git 核验对照两条证据链上的原始字节、每个时点所属批次、来源摘要与提交时间。除到期前后两笔成交外，另读扩展逐笔页核实价格和起点。若需重新向 OKX 取证，可对上述已签发原件运行 `python -B verify.py fetch "$a" "$b" --cache "$tmp/extra"`，不得重跑采集补签。

[独立核算](recheck.py)从当时原件中的 D2 概率反推逻辑分，只用收盘价直接计算七个归一化变化、前后两个小时和修正项。以十进制读取成交，逐笔核对三组方向、配对差值、过往涨跌分组、非重叠抽取、末段 22 个位置与按块区间。它不会调用 D3 签发或计分程序。
