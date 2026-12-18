"""Optional public-data replay for UTC 2026-12-17. No exchange authentication."""
import argparse
import json
from pathlib import Path
import subprocess
import numpy as np
import pandas as pd

A = 1797465600000
B = A+86400000
F = 300000
BN = 'https://fapi.binance.com/fapi/v1/'
OK = 'https://www.okx.com/api/v5/'
PAIR = 'BTC-USDT-SWAP'


def get(url):
    raw = subprocess.check_output(['curl','-fsS','--retry','3','--max-time','25',url])
    reply = json.loads(raw)
    if url.startswith(OK):
        assert reply['code']=='0'
        return reply['data']
    return reply


def bars(k,m):
    freq = m*60000
    n = 1440//m
    if k=='bn':
        arr = np.array(get(BN+f'klines?symbol=BTCUSDT&interval={m}m&startTime={A}&endTime={B-1}&limit={n}'),float)
        np.testing.assert_array_equal(arr[:,6],arr[:,0]+freq-1)
        data = arr[:,:6]
    else:
        rows = []
        for i in range(0,n,300):
            raw = get(OK+f'market/history-candles?instId={PAIR}&bar={m}m&after={B-i*freq}&limit=300')
            rows.extend(raw[:min(300,n-i)])
        arr = np.array(rows,float)[::-1]
        assert (arr[:,-1]==1).all()
        data = arr[:,[0,1,2,3,4,6]]
    np.testing.assert_array_equal(data[:,0],np.arange(A,B,freq))
    assert (data[:,2]>=data[:,[1,4]].max(1)).all() and (data[:,3]<=data[:,[1,4]].min(1)).all()
    assert (data[:,1:]>0).all() and np.isfinite(data).all()
    return data


def fees():
    rows = []
    for r in get(BN+f'fundingRate?symbol=BTCUSDT&startTime={A+F}&endTime={B+1000}&limit=5'):
        assert r['symbol']=='BTCUSDT'
        rows.append(('bn',int(r['fundingTime']),float(r['fundingRate']),float(r['markPrice'])))
    for r in get(OK+f'public/funding-rate-history?instId={PAIR}&after={B+1}&limit=3'):
        t = int(r['fundingTime'])
        mark = get(OK+f'market/history-mark-price-candles?instId={PAIR}&bar=5m&after={t}&limit=1')[0]
        assert r['instId']==PAIR and int(mark[0])==t-F and mark[-1]=='1'
        rows.append(('okx',t,float(r['realizedRate']),float(mark[4])))
    df = pd.DataFrame(sorted(rows),columns=['venue','ts_ms','rate','mark'])
    assert np.all(abs(df.ts_ms-np.tile(np.arange(A+96*F,B+1,96*F),2))<=1000)
    assert (df.mark>0).all() and np.isfinite(df.rate).all()
    return df


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Use a new output path with assertions enabled')
    entries = []
    for k in ['bn','okx']:
        five = bars(k,5)
        one = bars(k,1).reshape(288,5,6)
        other = np.column_stack([one[:,0,0],one[:,0,1],one[:,:,2].max(1),
                                 one[:,:,3].min(1),one[:,-1,4],one[:,:,5].sum(1)])
        np.testing.assert_allclose(five,other,rtol=0,atol=1e-7)
        print(k,'checked 288 bars against 1440 minutes',flush=True)
        entries.append(pd.DataFrame(five,columns=['t','open','high','low','close','btc']).assign(venue=k))
    data = pd.concat(entries,ignore_index=True)
    prices = fees()
    out.mkdir(parents=True)
    data.to_csv(out/'day.csv',index=False,float_format='%.16g')
    prices.to_csv(out/'settlements.csv',index=False)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    main(parser.parse_args().output)
