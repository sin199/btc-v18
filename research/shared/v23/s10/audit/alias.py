"""Reconstruct the 275-day L1 fit and attribute its original scores without changing any weights."""
import os
from pathlib import Path
import sys

for key in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
    os.environ[key] = '1'

import numpy as np
import pandas as pd

V23 = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(V23 / 'd6'))
import local
from core import CAL, D, END, archive

NAMES = ('eff12', 'move12', 'vol12')
COLS = [local.NAMES.index(name) for name in NAMES]


def verify_equal(x, bars):
    """Integer rolling distance, independent of local.features' Pandas rolling sums."""
    c = np.rint(bars.close.to_numpy() * local.SCALE).astype(np.int64)
    n = 12
    path = np.concatenate(([0], np.cumsum(np.abs(np.diff(c)))))
    length = path[n:] - path[:-n]
    formula = np.divide(c[n:] - c[:-n], length, out=np.zeros_like(length, dtype=float), where=length != 0)
    for col in COLS:
        np.testing.assert_array_equal(x[n:, col], np.round(formula, 8))


def reconstruct(venue):
    assert CAL == 275*D and END == 365*D
    model = local.fit(archive(venue, CAL), venue)
    assert model['features'] == local.NAMES and model['horizons'] == [30, 45, 60]
    coeffs = np.asarray(model['coef'])
    for col in COLS[1:]:
        np.testing.assert_allclose(coeffs[:, col], coeffs[:, COLS[0]], atol=1.1e-12, rtol=0)
    bars = archive(venue, END)
    x = local.features(bars)
    verify_equal(x, bars)
    # Read no evaluation returns, prices after T, correctness or trading costs from the ledger.
    z = pd.read_csv(V23 / 's10' / 'results' / f'90d-{venue}-30.csv.gz',
                    usecols=['t', 'delay', 'strong', 'follow', 'l1'])
    z = z[z.delay == 5].sort_values('t')
    idx = bars.t.searchsorted(z.t)
    np.testing.assert_array_equal(idx, np.arange(CAL + 12, END - 12))
    np.testing.assert_array_equal(bars.t.to_numpy()[idx], z.t)
    assert bars.t.iat[CAL-1] == model['trained_through']
    # Rebuild the price condition on the same closed-bar clock as s10/evaluate.py.
    c = bars.close
    limit = (((bars.high-bars.low)/c).rolling(12).mean()*1e4).round(1).clip(15, 45)
    hour = (c/c.shift(12) - 1)*1e4
    strong = (hour.abs()+1e-8 >= 2*limit) & (hour*c.diff(3) > 0)
    np.testing.assert_array_equal(strong.to_numpy()[idx], z.strong)
    np.testing.assert_array_equal(np.sign(hour.to_numpy()[idx]), z.follow)
    original = local.predict(bars, model)[idx, 0]
    np.testing.assert_array_equal(np.sign(original), z.l1)
    keep = z.strong.to_numpy() == 1
    trend = z.follow.to_numpy()[keep]
    # Decompose the existing signed score, with continuation positive even in a falling market.
    parts = x[idx[keep]] * coeffs[0] * trend[:, None]
    group = parts[:, COLS].sum(axis=1)
    rest = np.delete(parts, COLS, axis=1)
    np.testing.assert_allclose(group + rest.sum(axis=1), original[keep]*trend, atol=1e-12, rtol=0)
    return model, group, rest


def summary(label, group, rest):
    other = rest.sum(axis=1)
    total = group + other
    dominant = np.abs(group) > np.abs(other)
    leading = np.abs(group) > np.abs(rest).max(axis=1)
    overcome = (group < 0) & (other > 0) & (total < 0)
    n = len(group)
    def count(mask):
        return f'{mask.sum():,} ({mask.mean():.2%})'
    print(f'| {label} | {n:,} | {group.mean():+.6f} | {other.mean():+.6f} | {total.mean():+.6f} | '
          f'{count(group < 0)} | {count(dominant)} | {count(leading)} | {count(overcome)} |')


def main():
    fits = {v: reconstruct(v) for v in ('bn', 'okx')}
    print("""# L1 的一小时输入重复了几次

[原 L1 代码](../../d6/local.py) 对最近 12 根五分钟收盘计算路径效率。令 Δ 为一小时前到现在的收盘价差，D 为这 12 次相邻收盘价差的绝对值之和。D 为零时按原实现取零。

* eff12 等于 Δ / D。move12 使用固定一小时路径作分母，窗口恰为 12 时也等于 Δ / D。
* vol12 等于 move12 乘相对成交量。此处的分子和分母都是过去 12 根的平均成交量，合法输入的成交量为正，比值恒为 1。因此 vol12 没有提供额外成交量信息。
* 这三列是同一个量。原岭回归用相同的均方根归一化、相同的惩罚，三个系数因对称而相等。若合计标准化系数固定为 b，三个相等系数的平方和为 b²/3。重复列使这条信息承受的合计惩罚较轻，不能据此声称其预测影响正好增至三倍。

## 原样重训与核对

两所分别用最早 275 天按原程序拟合，训练标签止于第 275 天收盘。对每所全年 105,108 个有完整一小时输入的位置，以整数累计路径另算，三列逐值相同。后 90 天中每所 25,896 个评价时点的 30 分钟 L1 符号均与 S10 账本相同。这里只分析历史重训版。

| 市场 | 期限 | 训练行数 | eff12 | move12 | vol12 | 合并系数 |
|---|---:|---:|---:|---:|---:|---:|""")
    labels = {'bn':'币安', 'okx':'OKX'}
    for venue, (model, _, _) in fits.items():
        for h, n, coef in zip(model['horizons'], model['rows'], model['coef'], strict=True):
            weights = [coef[i] for i in COLS]
            print(f'| {labels[venue]} | {h} 分 | {n:,} | ' +
                  ' | '.join(f'{w:+.12f}' for w in (*weights, sum(weights))) + ' |')
    print("""
## 对 30 分钟方向的贡献

采用[筛选归因](selection.md)同一批强走势时点，在任何筛选前统计。只取 +5 档以避免重复计数。把每项原始分数乘以过去一小时方向，正值表示支持延续，负值表示支持反转。表里的分数不是概率或收益率。G 是重复三列的贡献之和，R 是其余 22 项的净贡献，原分数按走势对齐后等于 G + R。

| 市场 | 时点 | 平均 G | 平均 R | 平均总分 | G 逆势 | G 主导 | G 超过任一单项 | G 压过顺势的 R |
|---|---:|---:|---:|---:|---:|---:|---:|---:|""")
    for venue, (_, group, rest) in fits.items():
        summary(labels[venue], group, rest)
    group = np.concatenate([row[1] for row in fits.values()])
    rest = np.concatenate([row[2] for row in fits.values()])
    summary('两所', group, rest)
    print("""
* 主导按 G 的绝对值大于 R 的绝对值计。超过任一单项则只和其余 22 项中绝对贡献最大的单项比较。两种比例含义不同。
* 最后一列只计 R 顺势且 G 将原总分拉到逆势的时点。当 G 和 R 都指向反转时，即使 G 数值更大也不计入这一列。""")
    print(f"* 其余 22 项合起来也支持反转的有 {(rest.sum(axis=1)<0).sum():,} / {len(group):,} 个时点。"
          "一小时输入重复强化了逆势偏向，其他项也在同向作用。单凭这次分解无法断定去重后命中率会提高。")
    print("""
本页仅分解原分数，不改权重、不评价新模型、不读取测试期到期标签。两所和相邻时点高度相关，计数用于描述机制。在本目录运行 `python3 -B alias.py | diff -u alias.md -` 可复算本页。""")


if __name__ == '__main__':
    main()
