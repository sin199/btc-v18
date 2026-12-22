"""Inputs and frozen alert timestamps only. No scoring, future positions or ledgers."""
import sys
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOLD = HERE.parent / 'hold'
sys.path.insert(0, str(HOLD))
import venues
from venues import D, H, STEP, TIMING, np, pd, inputs
import feed
import source
from model import clocks, rate
from balance import load
from learn import read

GROUPS = [('okx', y) for y in range(2022, 2027)] + [('bn', 2026)]
ROOT = HERE.parents[2]


def verify(*names):
    venues.verify('DATA', 'PREDICTIONS')
    for name in ('INPUTS', *names):
        subprocess.run(['sha256sum', '--quiet', '-c', name+'.sha256'], cwd=HERE, check=True)


def binance(b, ticks):
    a = np.fromfile(ROOT/'binance.bin', '<f8').reshape(-1, 10)
    np.testing.assert_array_equal(a[:, 0] + STEP, b.t)
    np.testing.assert_array_equal(a[:, 1:6], b.values[:, 1:])
    with np.load(ROOT/'minute.npz') as z:
        v, buy = z['v'], z['buy']
        assert v.shape == buy.shape == (365*D, 5)
        assert (v > 0).all() and (buy >= 0).all() and (v >= buy).all()
        np.testing.assert_allclose(z['c'].ravel()*feed.SCALE, ticks[:, 3], rtol=0, atol=1e-5)
        qty = np.column_stack([v.sum(1), buy.sum(1)])
        np.testing.assert_allclose(qty, a[:, [5, 7]], atol=1e-6, rtol=0)
    return a[:, [5, 7]]


def market(k, y):
    assert (k, y) in GROUPS
    if y < 2024:
        b, ticks, valid = source.tape(k, y)
        return b, ticks, valid, None, inputs(b)
    if (k, y) == ('okx', 2026):
        return venues.tape(k, y)
    full = feed.bars(k)
    lo = (y-2024)*365*D
    hi = lo + (365 if y == 2026 else 635)*D
    b = full.iloc[lo:hi].reset_index(drop=True)
    ticks = feed.minute(k, full)[5*lo:5*hi]
    valid = feed.usable(k, full)[lo:hi-H]
    x = inputs(full).iloc[lo:hi].reset_index(drop=True)
    qty = binance(b, ticks) if k == 'bn' else None
    return b, ticks, valid, qty, x


def calendar(k, y, b):
    root = TIMING if y < 2024 else feed.HERE
    old = read(root/'forecasts/calls.csv')
    part = old[(old.venue == k) & (old.year == y)].reset_index(drop=True)
    j = part.j if y < 2024 else part.i
    if y < 2024:
        a1 = part.a1
    else:
        frozen = load(y, k)[0]['A1']
        r = rate(frozen, clocks(b, inputs(b)).iloc[j])/frozen['cuts']
        assert np.all(r.max(1) >= 1)
        a1 = np.sign(r[:, 0]-r[:, 1]).astype(int)
    day = 275 + 30*((j//D-275)//30)
    assert j.is_monotonic_increasing and j.is_unique and j.min() >= 275*D
    assert j.max()+H < len(b) and (abs(a1) == 1).all()
    np.testing.assert_array_equal(b.t.values[j], part.t)
    return pd.DataFrame(dict(venue=k, year=y, j=j, t=part.t, block=day, a1=a1,
                             hour=part.hour, long=1, short=-1, original=part['all']))
