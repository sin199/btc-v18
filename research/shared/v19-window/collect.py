"""Optional reconstruction of the first UTC day following the frozen archive."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
F = 300000
A = 1797379200000
B = A + 288*F
TIMES = np.arange(A,B,F)
OK = 'https://www.okx.com/api/v5/'
BN = 'https://fapi.binance.com/fapi/v1/'
PAIR = 'BTC-USDT-SWAP'
TAPE = 'https://www.okx.com/cdn/okex/traderecords/trades/daily/20261216/BTC-USDT-SWAP-trades-2026-12-16.zip'


def download(url):
    return subprocess.check_output(['curl','-fsS','--max-time','120','--retry','2',url])


def request(url):
    data = json.loads(download(url))
    if url.startswith(OK):
        assert data['code'] == '0'
        return data['data']
    return data


def flow(start, end):
    rows = request(OK+f'rubik/stat/taker-volume-contract?instId={PAIR}&period=5m'
                       f'&begin={start-F}&end={end-1}&limit=100')
    a = np.array(rows, dtype=float)[::-1]
    a = a[a[:,0] >= start]
    np.testing.assert_array_equal(a[:,0],np.arange(start,end,F))
    return .01*a[:,1:]


def tape_check(path, bars):
    if not path.exists():
        path.write_bytes(download(TAPE))
    pieces = []
    last = int(np.load(ROOT/'okx-minute.npz')['a'][-1,-1,2])
    with ZipFile(path) as z, z.open(z.namelist()[0]) as f:
        for part in pd.read_csv(f, chunksize=400000):
            p = part[part.created_time >= A].copy()
            if p.empty:
                continue
            assert p.instrument_name.eq(PAIR).all() and p.side.isin(['buy','sell']).all()
            assert p.trade_id.iloc[0] == last+1 and (np.diff(p.trade_id)==1).all()
            last = int(p.trade_id.iloc[-1])
            assert p.created_time.is_monotonic_increasing
            p['btc'] = .01*p['size']
            p['buy'] = p.btc.where(p.side=='buy',0)
            pieces.append(p.groupby((p.created_time//F)*F).agg(
                o=('price','first'),h=('price','max'),l=('price','min'),c=('price','last'),
                v=('btc','sum'),buy=('buy','sum'),n=('price','size')))
    total = pd.concat(pieces).groupby(level=0).agg(dict(
        o='first',h='max',l='min',c='last',v='sum',buy='sum',n='sum'))
    np.testing.assert_array_equal(total.index,TIMES[:192])
    np.testing.assert_allclose(total.iloc[:,:4],bars[:192,1:5],rtol=0,atol=1e-6)
    flow_ok = np.isclose(total.v,bars[:192,5],atol=1e-6,rtol=0)
    agrees = np.isclose(total.buy,bars[:192,6],atol=1e-6,rtol=0)
    rejected = np.flatnonzero(~(flow_ok & agrees))
    bars[rejected,6] = np.nan
    return dict(trades=int(total.n.sum()), checked_bars=len(total), last_id=last,
                rejected=rejected.tolist(),
                archive_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--tape',type=Path,required=True,help='Local zip cache outside the repository')
    args = parser.parse_args()
    bn = np.array(request(BN+f'klines?symbol=BTCUSDT&interval=5m&startTime={A}&endTime={B-1}&limit=288'),float)
    np.testing.assert_array_equal(bn[:,6],TIMES+F-1)
    ok = np.array(request(OK+f'market/history-candles?instId={PAIR}&bar=5m&after={B}&limit=300'),float)[:288][::-1]
    assert (ok[:,-1]==1).all()
    prior = np.load(ROOT/'okx-minute.npz')['a'][-100:,:,7:9].sum(axis=1)
    old = flow(A-100*F,A)
    np.testing.assert_allclose(old[:,1],prior[:,1],rtol=0,atol=1e-6)
    volumes = np.vstack([flow(k,min(k+96*F,B)) for k in range(A,B,96*F)])
    valid = np.isclose(volumes.sum(axis=1),ok[:,6],rtol=0,atol=1e-6)
    okx = np.column_stack([ok[:,[0,1,2,3,4,6]],volumes[:,1]])
    okx[~valid,6] = np.nan
    check = tape_check(args.tape,okx)
    check['volume_delta_btc'] = {int(i):round(ok[i,6]-sum(volumes[i]),8)
                                for i in np.flatnonzero(~valid)}
    check['missing_buy'] = np.flatnonzero(~np.isfinite(okx[:,6])).tolist()
    tables = []
    for k,b in [('bn',bn[:,[0,1,2,3,4,5,9]]),('okx',okx)]:
        np.testing.assert_array_equal(b[:,0],TIMES)
        assert (b[:,2]>=b[:,[1,4]].max(1)).all() and (b[:,3]<=b[:,[1,4]].min(1)).all()
        assert (b[:,5]>0).all()
        assert (((b[:,5]>=b[:,6])&(b[:,6]>=0))|np.isnan(b[:,6])).all()
        tables.append(pd.DataFrame(b,columns=['t','open','high','low','close','btc','buy']).assign(venue=k))
    funding = []
    for row in request(BN+f'fundingRate?symbol=BTCUSDT&startTime={A+F}&endTime={B+1000}&limit=5'):
        assert row['symbol']=='BTCUSDT'
        funding.append(('bn',int(row['fundingTime']),float(row['fundingRate']),float(row['markPrice'])))
    for row in request(OK+f'public/funding-rate-history?instId={PAIR}&after={B+1}&limit=3'):
        t = int(row['fundingTime'])
        mark = request(OK+f'market/history-mark-price-candles?instId={PAIR}&bar=5m&after={t}&limit=1')[0]
        assert row['instId']==PAIR and int(mark[0])==t-F and mark[-1]=='1'
        funding.append(('okx',t,float(row['realizedRate']),float(mark[4])))
    rates = pd.DataFrame(sorted(funding),columns=['venue','ts_ms','rate','mark'])
    assert np.all(abs(rates.ts_ms-np.tile(np.arange(A+96*F,B+1,96*F),2))<=1000)
    args.output.mkdir(exist_ok=True,parents=True)
    pd.concat(tables).to_csv(args.output/'day.csv',index=False,float_format='%.12g')
    rates.to_csv(args.output/'settlements.csv',index=False)
    (args.output/'okx.json').write_text(json.dumps(check,indent=2)+'\n')
    print('PASS: 288 bars per venue, six settlements, OKX',check)


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    main()
