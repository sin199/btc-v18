"""Compare all normalized snapshots to the cached public daily archives by a separate decoder."""
from pathlib import Path
import sys
from hashlib import sha256
import io
from zipfile import ZipFile
import numpy as np
import pandas as pd


def run(raw,folder):
    sources = pd.read_csv(folder/'sources.csv',keep_default_na=False)
    assert sources.day.tolist()==pd.date_range('2022-09-16','2026-12-22').strftime('%Y-%m-%d').tolist()
    arrays = []
    for r in sources.itertuples():
        if not r.sha256:
            assert r.valid==0
            continue
        f = raw/r.url.split('/')[-1]
        assert sha256(f.read_bytes()).hexdigest()==r.sha256==Path(str(f)+'.CHECKSUM').read_text().split()[0]
        with ZipFile(f) as z:
            a = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])),usecols=[0,1,2,6],
                            float_precision='round_trip',dtype={'sum_open_interest':float,'count_long_short_ratio':float})
        assert a.symbol.eq('BTCUSDT').all()
        ts = pd.to_datetime(a.create_time,utc=True)
        stamp = (ts.astype('int64')//1000000).values
        keep = (stamp%300000==0)&(ts.dt.strftime('%Y-%m-%d')==r.day)
        arrays.append(np.c_[stamp[keep],a.values[keep,2:].astype('float64')])
    a = np.vstack(arrays)
    a = a[np.argsort(a[:,0])]
    b = np.unique(a[:,0],return_index=True,return_counts=True)
    good = np.isfinite(a).all(1)&(a.min(axis=1)>0)
    keep = good[b[1]].copy()
    for i in np.flatnonzero(b[2]>1):
        group = a[b[1][i]:b[1][i]+b[2][i]]
        keep[i] &= (group==group[0]).all()
    expected = a[b[1][keep]]
    result = pd.read_csv(folder/'metrics.csv.gz',float_precision='round_trip')
    np.testing.assert_array_equal(expected,result.values)
    assert len(result)==sources.valid.sum()
    print('checked',len(result),'snapshots in',sum(sources.sha256!=''),'archives')


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
