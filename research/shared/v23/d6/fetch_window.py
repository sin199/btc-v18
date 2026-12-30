"""Public closed candles for an offline comparison only. No predictions or orders."""
import json
from pathlib import Path
import sys
import pandas as pd
import numpy as np
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/'forward'),str(HERE.parent/'supervised')]
import feeds
from core import STEP, validate, COLS
END = int(pd.Timestamp('2026-12-30T14:30Z').timestamp()*1000)
START = END - 72*STEP

def collect(k):
    if feeds._clock(k) < END+STEP: raise ValueError('period is not yet closed')
    rows=[]
    for i in range(0,361,100):
        end = END-i*STEP
        count = min(361-i,100)
        if k=='okx':
            data,_=feeds._fetch(k,'market/history-candles',instId='BTC-USDT-SWAP',bar='5m',after=end,limit=count)
        else:
            data,_=feeds._fetch(k,'v1/klines',symbol='BTCUSDT',interval='5m',endTime=end-1,limit=count)
        if len(data)!=count: raise ValueError('gap')
        for r in data:
            t=int(r[0])+STEP
            if (k=='okx' and r[8]!='1') or (k=='bn' and int(r[6])!=t-1):raise ValueError('open bar')
            vol=float(r[6 if k=='okx' else 5])
            if not float(r[3])-.01<=float(r[7])/vol<=float(r[2])+.01:raise ValueError('invalid average')
            rows.append([t,*map(float,r[1:5]),vol])
    df=pd.DataFrame(sorted(rows),columns=COLS)
    validate(df)
    np.testing.assert_array_equal(df.t,np.arange(START-288*STEP,END+STEP,STEP))
    return df

if __name__=='__main__':
    out=Path(sys.argv[1]);out.mkdir(exist_ok=True)
    for v in ('okx','bn'):
        try:
            b=collect(v)
        except feeds.FeedError as e:
            print(v,'unavailable',e)
            continue
        b.to_csv(out/(v+'.csv'),index=False,mode='x')
        print(v,len(b),'closed bars')
