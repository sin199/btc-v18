"""Check 2024-10-28 Binance zeros independently against the official daily files."""
from pathlib import Path
from zipfile import ZipFile
import argparse
import io
from history import DAY, cached, hashof, pd, np

def run(out,cache):
    out.mkdir(parents=True,exist_ok=False)
    parts = []
    candles = []
    for period,ms in [('1m',60000),('5m',300000)]:
        name='BTCUSDT-'+period+'-2024-10-28'
        url='https://data.binance.vision/data/futures/um/daily/klines/BTCUSDT/'+period+'/'+name+'.zip'
        raw=cached(cache,url)
        check=cached(cache,url+'.CHECKSUM').decode().split()[0]
        assert hashof(raw)==check
        with ZipFile(io.BytesIO(raw)) as z:
            d=pd.read_csv(z.open(name+'.csv'))
        assert len(d)==DAY//ms and (d.open_time.diff().dropna()==ms).all()
        assert (d.volume.eq(0)==d['count'].eq(0)).all()
        parts.append(dict(url=url,sha256=hashof(raw),official=check,zeros=d.volume.eq(0).sum()))
        candles.append(d)
    m,b=candles
    a=m.groupby(m.open_time//300000).agg(dict(open_time='first',open='first',high='max',
                                                low='min',close='last',volume='sum',count='sum'))
    # An empty minute can carry a stale price. Count only trades when a bar resumes.
    a.index=b.index
    bad=(a-b[a.columns]).abs().max(axis=1)>1.e-8
    a.loc[bad].join(b.loc[bad,a.columns],rsuffix='_official').to_csv(out/'all_minutes_mismatch.csv',index=False)
    by=m.open_time//300000
    real=m[m.volume>0].groupby(by).agg(dict(open='first',high='max',low='min',close='last',
                                             volume='sum',count='sum'))
    active=b[b.volume>0]
    np.testing.assert_array_equal(real.index,active.open_time//300000)
    np.testing.assert_allclose(real,active[real.columns],rtol=0,atol=1.e-8)
    np.testing.assert_array_equal(a['count'],b['count'])
    np.testing.assert_allclose(a.volume,b.volume,rtol=0,atol=1.e-8)
    a[a.volume==0].to_csv(out/'paused.csv',index=False)
    pd.DataFrame(parts).to_csv(out/'proof.csv',index=False)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    parser.add_argument('cache',type=Path)
    args=parser.parse_args()
    run(args.out,args.cache)
