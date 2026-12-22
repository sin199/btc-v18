"""Check native Binance minute volume against 27 public packages and local 5m aggregates."""
import io
from zipfile import ZipFile
from markets import Path, sys, ROOT, D, feed, market, pd, np, verify


def run(cache, out):
    verify()
    cache.mkdir(exist_ok=True, parents=True)
    b, m, _, qty, _ = market('bn', 2026)
    ref = pd.read_csv(feed.HERE/'prices/sources.csv')
    start = int(b.t.iat[0]) - feed.STEP
    seen = np.zeros(len(m), bool)
    rows = []
    with np.load(ROOT/'minute.npz') as data:
        vb = np.column_stack([data['v'].ravel(), data['buy'].ravel()])
    for r in ref[(ref.venue == 'bn') & (ref['last'] >= start)].itertuples():
        assert r.url.startswith(feed.BN) and r.url.endswith(r.period+'.zip')
        raw = feed.cached(cache, r.url)
        name = r.url.split('/')[-1]
        assert feed.hashof(raw) == r.sha256 == r.official
        assert feed.cached(cache, r.url+'.CHECKSUM').decode().split() == [r.sha256, name]
        with ZipFile(io.BytesIO(raw)) as z:
            x = pd.read_csv(z.open(name[:-4]+'.csv'))
        t = x.iloc[:, 0].to_numpy(dtype=np.int64)
        use = (t >= start) & (t < feed.STOP)
        idx = (t[use]-start)//60000
        assert np.all(np.diff(t) == 60000) and not seen[idx].any()
        assert np.all(t[use] == start+idx*60000) and np.all(x.iloc[:, 6].values == t+59999)
        np.testing.assert_allclose(x.values[use, 1:5]*feed.SCALE, m[idx], atol=1e-5, rtol=0)
        np.testing.assert_allclose(x.values[use][:, [5, 9]], vb[idx], atol=1e-9, rtol=0)
        seen[idx] = True
        rows.append(dict(period=r.period, url=r.url, sha256=r.sha256, minutes=len(idx)))
    assert seen.all() and len(rows) == 27 and len(qty) == D*365
    pd.DataFrame(rows).to_csv(out, index=False)
    print(len(rows), len(m), len(qty))


if __name__ == '__main__':
    run(Path(sys.argv[1]), Path(sys.argv[2]))
