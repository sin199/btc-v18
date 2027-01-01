"""Trace frozen decisions through the L1/G2/W pipeline. No training or tuning."""
from collections import Counter
import csv
import gzip
from pathlib import Path
import sys


RESULTS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'results'
STAGES = ('始终顺势', '始终逆势', 'D1', 'D6', 'L1', 'L1 同向核对', 'G2', 'W', 'S 全量', 'S@W')


def rows(venue):
    times = set()
    with gzip.open(RESULTS / f'90d-{venue}-30.csv.gz', 'rt', encoding='utf8') as stream:
        for r in csv.DictReader(stream):
            assert (r['era'], r['venue'], r['h']) == ('90d', venue, '30')
            if int(r['delay']) != 5:
                continue
            t = int(r['t'])
            assert t not in times and t % 300000 == 0
            times.add(t)
            if int(r['strong']) != 1:
                continue
            follow, fade, d1, d6, l1, g2, w, s = (
                int(r[key]) for key in ('follow', 'fade', 'd1', 'd6', 'l1', 'g2', 'w', 'S'))
            assert follow in (-1, 1) and follow == -fade
            assert all(x in (-1, 1) for x in (d1, d6, l1, s))
            agree = l1 if l1 in (d1, d6) else 0
            assert g2 in (0, agree) and w in (0, g2)
            stages = (follow, fade, d1, d6, l1, agree, g2, w, s, s if w else 0)
            assert r['reason'] == '' and r['actual'] != ''
            change = float(r['exit_px']) - float(r['entry'])
            actual = (change > 0) - (change < 0)
            assert actual == float(r['actual'])
            # In these coordinates +1 always denotes continuation, even after a fall.
            votes = {k: v * follow for k, v in zip(STAGES, stages, strict=True)}
            yield (actual * follow, votes, float(r['w_14']) if w else None, float(r['S_14']))
    assert len(times) == 25896


def counts(data, stage):
    c = Counter((y, votes[stage]) for y, votes, _, _ in data)
    issued = sum(n for (_, v), n in c.items() if v)
    trend = sum(n for (_, v), n in c.items() if v == 1)
    up = sum(n for (y, _), n in c.items() if y == 1)
    covered = c[1, 1] + c[1, -1]
    right = c[1, 1] + c[-1, -1]
    return (f"| {stage} | {trend:,} | {issued-trend:,} | {len(data)-issued:,} | "
            f"{right:,} / {issued:,} | {c[1, 1]:,} / {up:,} ({c[1, 1]/up:.2%}) | "
            f"{c[1, 1]:,} / {covered:,} ({c[1, 1]/covered:.2%}) | {c[-1, -1]:,} |")


def section(title, data):
    n = Counter(y for y, *_ in data)
    print(f'## {title}\n')
    print(f"全部 {len(data):,} 个强走势时点中，实际延续 {n[1]:,}，反向 {n[-1]:,}，持平 {n[0]}。\n")
    print('| 判断 | 顺势票 | 逆势票 | 无票 | 正确 / 发出 | 延续识别率（全部） | 延续识别率（有票） | 反向判对 |')
    print('|---|---:|---:|---:|---:|---:|---:|---:|')
    for stage in STAGES:
        print(counts(data, stage))
    print()
    paired = [(y, a['W'], a['S@W'], w, s) for y, a, w, s in data if a['W']]
    delta = Counter()
    for y, old, new, _, _ in paired:
        delta[y] += int(y == new) - int(y == old)
    fixed = sum(y == new and y != old for y, old, new, *_ in paired)
    broken = sum(y == old and y != new for y, old, new, *_ in paired)
    assert fixed - broken == delta[1] + delta[-1]
    net_w = sum(r[3] for r in paired)/len(paired)
    net_s = sum(r[4] for r in paired)/len(paired)
    print(f"同样 {len(paired):,} 笔，W 换成 S 后，延续判对数变化 {delta[1]:+d}，反向判对数变化 "
          f"{delta[-1]:+d}。改对 {fixed}，改错 {broken}，净变化 {fixed-broken:+d}，少发 0。"
          f"平均每笔费后从 {net_w:.2f} bp 变为 {net_s:.2f} bp。")


def main():
    bn, okx = list(rows('bn')), list(rows('okx'))
    print("""# 明显单边走势中，延续判断从哪一步消失

只复算 S10 已生成的 90 天 30 分钟账本，延迟 5 分钟取价，再等满 30 分钟。事前沿用 `strong=1`，即过去一小时绝对涨跌至少为保护距离的两倍，过去 15 分钟同向。先取全部符合条件的时点，再分别统计各模型的方向和缺席。事后价格与上一小时同向算延续，反向算逆转，持平计错。跌后反弹和涨后回撤都属于逆转。

D1、D6 是原始方向对照，L1 决定候选方向。L1 同向核对要求 D1、D6 至少有一个同意 L1。G2 在这组条件上再计入价格保护，W 再暂停与 T9 冲突的判断。这里只拆解条件的筛选效果，顺序不代表浏览器执行顺序。两列延续识别率使用相同的判对数，分母分别为全部实际延续和本行给出方向的实际延续。无票不算判对或判错。

S 全量为冻结的新模型，S@W 只在 W 给出方向的时点替代 W，费用沿用账本双边约 14 bp 和资金费。两所时点高度相关且相邻预测重叠。这里只作历史归因，无法据此声称前瞻能力。

在本目录运行 `python3 -B selection.py | diff -u selection.md -` 可复算本页。
""")
    for name, table in [('两所合计', bn + okx), ('币安', bn), ('OKX', okx)]:
        section(name, table)
        print()
    print("""## 归因结论

在 L1 选边时，延续票就已经极少。D1 与 D6 也偏逆势，但各自仍有数百张延续票，它们同时反对才能否决 L1，且无法改判。G2 与 W 主要减少逆势票。去掉保护不能让 L1 学会识别延续，直接把所有判断反向也会在逆转时失效。

S 在 W 原时点上找回了部分延续，却几乎等量损失了逆转判断。两所的平均费后收益均下降，当前证据不支持替换。""")


if __name__ == '__main__':
    main()
