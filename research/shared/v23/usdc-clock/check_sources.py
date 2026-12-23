"""Independent ZIP/CSV/decimal decoder, plus five-minute reconciliation."""
import csv,json,sys
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from pathlib import Path
from hashlib import sha256
from io import TextIOWrapper
from zipfile import ZipFile
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
LOW,HIGH = 1725148800000,1797984000000


def decode(args):
    cache,record = args
    url,kind,rows,digest,official = record
    path = cache/(url.split('/')[-1] if official else 'dec.json')
    assert sha256(path.read_bytes()).hexdigest()==digest
    if not official:
        a = json.loads(path.read_text())
        assert len(a)==rows and all(r['symbol']=='BTCUSDC' for r in a)
        return 0,[(int(r['fundingTime']),float(r['fundingRate']),float(r['markPrice'])) for r in a]
    assert Path(str(path)+'.CHECKSUM').read_text().split()==[digest,path.name]
    data = []
    with ZipFile(path) as z, z.open(z.namelist()[0]) as stream:
        seq = csv.reader(TextIOWrapper(stream))
        next(seq)
        for a in seq:
            if kind==0:
                assert a[1]=='8'
                data.append((int(a[0]),float(a[2]),np.nan))
            else:
                t = int(a[0])
                assert int(a[6])+1-t==kind*60000
                data.append([t,*[int(Decimal(v)*10000) for v in a[1:5]],int(Decimal(a[5])*1000000)])
    assert len(data)==rows
    return kind,data


def run(cache):
    sources = pd.read_csv(ROOT/'data/sources.csv')
    assert sources.source.is_unique and sources.official.sum()==125
    with np.load(ROOT/'data/bars.npz') as z:
        arrays = {1:z['one'],5:z['five']}
        good = z['good']
    missing = {k:np.ones(len(a),bool) for k,a in arrays.items()}
    rates = []
    with ProcessPoolExecutor(3) as pool:
        for n,rows in pool.map(decode,[(cache,row) for row in sources.itertuples(index=False,name=None)]):
            if not n:
                rates.extend(rows)
                continue
            a = np.asarray(rows,np.int64)
            j,remainder = np.divmod(a[:,0]-LOW,n*60000)
            assert not remainder.any() and min(j)>=0 and len(j)==len(set(j)) and missing[n][j].all()
            np.testing.assert_array_equal(a[:,1:],arrays[n][j])
            missing[n][j] = False
    pending = []
    for n,a in arrays.items():
        assert not a[missing[n]].any() and len(a)==(HIGH-LOW)//(60000*n)
        o,h,l,c,v = a.T
        pending.append(((v<=0)|(l<=0)|(l>o)|(l>c)|(h<o)|(h<c)).reshape(-1,5//n).any(1))
    o,h,l,c,v = arrays[1].T
    bars = np.c_[o[::5],np.maximum.reduceat(h,np.arange(0,len(h),5)),
                 np.minimum.reduceat(l,np.arange(0,len(l),5)),c[4::5],np.add.reduceat(v,np.arange(0,len(v),5))]
    mis = np.max(abs(bars-arrays[5]),axis=1)>0
    bad = pending[0]|pending[1]
    excluded = pd.read_csv(ROOT/'data/excluded.csv')
    np.testing.assert_array_equal(~good,mis|bad)
    np.testing.assert_array_equal(excluded.t,np.where(~good)[0]*300000+LOW)
    np.testing.assert_array_equal(excluded.mismatch,mis[~good])
    np.testing.assert_array_equal(excluded.invalid,bad[~good])
    fund = pd.read_csv(ROOT/'data/funding.csv',float_precision='round_trip')
    np.testing.assert_array_equal(sorted(rates),fund.iloc[:,:3].values)
    np.testing.assert_array_equal(fund.stamp,range(LOW,HIGH+1,28800000))
    assert (fund.calc_time-fund.stamp).abs().max()<=1000
    print('verified',len(arrays[1]),len(arrays[5]),len(rates),'excluded',sum(~good))


if __name__=='__main__':
    run(Path(sys.argv[1]))
