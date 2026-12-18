"""Public candles and taker summaries. Archive all received bars including failed alignment."""
import argparse
import json
from pathlib import Path
import subprocess
import time

import numpy as np
import pandas as pd

F = 300000
STOP = 1797552000000
BN = 'https://fapi.binance.com/fapi/v1/'
OK = 'https://www.okx.com/api/v5/'
PAIR = 'BTC-USDT-SWAP'


def get(url):
    data = json.loads(subprocess.check_output(['curl','-fsSL','--max-time','15','--retry','2',url]))
    if url.startswith(OK):
        assert data['code']=='0'
        return data['data']
    return data


def clocks():
    t1 = int(get(BN+'time')['serverTime'])
    t2 = int(get(OK+'public/time')[0]['ts'])
    now = int(time.time()*1000)
    assert max(t1,t2,now)-min(t1,t2,now)<60000
    return dict(binance_ms=t1,okx_ms=t2,local_ms=now)


def candles(k,start,end,flow=True):
    t = np.arange(start,end,F)
    assert 1<=len(t)<=96 and start%F==end%F==0
    if k=='bn':
        data = get(BN+f'klines?symbol=BTCUSDT&interval=5m&startTime={start}&endTime={end-1}&limit={len(t)}')
        assert all(int(r[6])==int(r[0])+F-1 for r in data)
        arr = np.asarray(data,float)
        z = pd.DataFrame(arr[:,:6],columns=['t','o','h','l','c','v'])
        z['total'],z['buy'] = arr[:,5],arr[:,9]
    else:
        data = get(OK+f'market/history-candles?instId={PAIR}&bar=5m&after={end}&limit={len(t)}')[::-1]
        assert all(r[-1]=='1' for r in data)
        z = pd.DataFrame(np.asarray(data,float)[:,[0,1,2,3,4,6]],columns=['t','o','h','l','c','v'])
        if flow:
            url = (OK+f'rubik/stat/taker-volume-contract?instId={PAIR}&period=5m'
                      f'&begin={start-F}&end={end-1}&limit=100')
            buy = pd.DataFrame(get(url),columns=['t','sell','buy']).astype(float)
            buy['total'] = .01*(buy.buy+buy.sell)
            buy['buy'] *= .01
            z = z.merge(buy[['t','total','buy']],on='t',how='left',validate='1:1')
    np.testing.assert_array_equal(z.t,t)
    assert (z.h>=z[['o','c']].max(axis=1)).all() and (z.l<=z[['o','c']].min(axis=1)).all()
    assert (z.l>0).all() and (z.v>0).all()
    if flow:
        z['ok'] = np.isclose(z.total,z.v,atol=1e-6,rtol=1e-7)&z.buy.between(0,z.v)
    else:
        z = z[['t','o','h','l','c','v']]
    return z.assign(venue=k)


def write(df,out):
    if out.exists():
        raise FileExistsError(out)
    df.to_csv(out,index=False,float_format='%.17g')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path)
    args = p.parse_args()
    assert __debug__ and min(clocks().values())>=STOP
    data = pd.concat([candles(k,STOP-96*F,STOP) for k in ('bn','okx')])
    print(data.groupby('venue').ok.agg(['size','sum']))
    write(data,args.output)
