"""Frozen timestamps and market inputs for the intraminute path experiment."""
from pathlib import Path
import gzip
import sys
import subprocess

HERE = Path(__file__).resolve().parent
SKEW = HERE.parent/'skew'
sys.path.insert(0, str(SKEW))
import markets
from markets import read, np, pd, D, H, STEP, inputs
import gather
from gather import SCALE, SLOT, MINUTE, DAY

FIRST = gather.millis('2020-01-01')
STOP = gather.millis('2020-11-01')
assert STOP-FIRST == 305*DAY
NEW = 'bn-oct'
SERIES = {f'okx-{y}': 360 for y in range(2022, 2026)}
SERIES.update({'okx-2026': 90, 'bn-2026': 90, 'bn-2020': 330, 'bn-2021': 330, NEW: 30})


def verify(*stages):
    markets.verify('FORECASTS')
    for name in ('INPUTS', *stages):
        subprocess.run(['sha256sum', '--quiet', '-c', name+'.sha256'], cwd=HERE, check=True)


def collect(out, cache):
    verify()
    cache.mkdir(parents=True, exist_ok=True)
    trace = []
    data = gather.binance(cache, trace, '2020-01-01', '2020-10-01', FIRST, 305)
    old = read(gather.DATA/'sources.csv').query("kind == 'minutes'").set_index('month')
    for r in trace[1:]:
        assert r['sha256'] == old.at[r['month'], 'sha256']
    np.testing.assert_array_equal(data[31*1440:], gather.unpack()[:274*1440])
    rates = []
    for dt in ['2020-10', '2020-11']:
        url = gather.BN+f'monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{dt}.zip'
        row, rows = gather.parse_funding(cache, ('bn', dt, url))
        trace.append(dict(month=dt, kind='rate', url=url, sha256=row['response_sha256'],
                          official=row['official_sha256'], rows=len(rows)))
        rates.extend(rows)
    f = pd.DataFrame(rates).sort_values('stamp')
    f = f[f.stamp.between(FIRST+275*DAY, STOP)]
    np.testing.assert_array_equal(f.stamp, np.arange(FIRST+275*DAY, STOP+1, SLOT))
    out.mkdir(exist_ok=False, parents=True)
    pd.DataFrame(trace).to_csv(out/'sources.csv', index=False)
    f.to_csv(out/'rates.csv', index=False)
    jan = data[:31*1440, :5].copy()
    jan[:, 1:4] -= jan[:, :1]
    jan[1:, 0] = np.diff(jan[:, 0])
    (out/'january.gz').write_bytes(gzip.compress(jan.tobytes(), mtime=0))
    print(len(trace), len(data), len(f), 'zero volume', (data[:, 4] == 0).sum())


def early():
    jan = np.frombuffer(gzip.decompress((HERE/'data/january.gz').read_bytes()),
                        dtype='<i4').reshape(31*1440, 5).copy()
    jan[:, 0] = jan[:, 0].cumsum()
    jan[:, 1:4] += jan[:, :1]
    m = np.vstack([jan, gather.unpack()[:274*1440, :5]])
    z = m.reshape(-1, 5, 5)
    gap = (z[:, :, 4] == 0).any(1)
    b = pd.DataFrame(dict(t=FIRST+(np.arange(len(z))+1)*STEP,
         open=z[:, 0, 0]/SCALE, high=z[:, :, 1].max(1)/SCALE, low=z[:, :, 2].min(1)/SCALE,
         close=z[:, -1, 3]/SCALE, volume=np.where(gap, 0., z[:, :, 4].sum(1)/1000)))
    valid = np.lib.stride_tricks.sliding_window_view(~gap, H+1).all(1)
    return b, m[:, :4], valid, inputs(b)


def market(tag):
    assert tag in SERIES
    if tag == NEW:
        return early()
    k, y = tag.split('-')
    fn = gather.tape if tag in ('bn-2020', 'bn-2021') else markets.market
    b, m, v, _, x = fn(k, int(y))
    return b, m, v, x


def calendar(tag, b, x, valid, out):
    from model_flow import a1
    from model import save
    if tag == NEW:
        tree, g = a1('bn', 2020, b, x, valid)
        save(out/'oct-tree.json', tree)
        g['hour'] = np.where(x.ret12.values[g.j] == 0, g.a1, np.sign(x.ret12.values[g.j]))
        g['block'] = 275
        g['original'] = np.nan
    else:
        k, year = tag.split('-')
        table = gather.HERE if tag in ('bn-2020', 'bn-2021') else SKEW
        old = read(table/'forecasts/calls.csv')
        g = old[(old.venue == k) & (old.year == int(year))].copy()
    np.testing.assert_array_equal(b.t.values[g.j], g.t)
    assert g.j.is_monotonic_increasing and g.t.is_unique and len(g)
    cols = ['venue', 'year', 'block', 'j', 't', 'a1', 'hour', 'original']
    return g[cols].assign(segment=tag, long=1, short=-1).reset_index(drop=True)


if __name__ == '__main__':
    collect(Path(sys.argv[1]), Path(sys.argv[2]))


def prefix(tag, b, m):
    # Same pre-sample convention as the frozen price features. No synthetic warmup.
    if tag not in ('okx-2025', 'okx-2026', 'bn-2026'):
        return b, m, 0
    k, year = tag.split('-')
    full = gather.feed.bars(k)
    lo = (int(year)-2024)*365*D
    before = full.iloc[lo-14:lo]
    assert before.t.iat[-1]+STEP == b.t.iat[0]
    z = gather.feed.minute(k, full)[5*(lo-14):5*lo]
    return pd.concat([before, b], ignore_index=True), np.vstack([z, m]), 14
