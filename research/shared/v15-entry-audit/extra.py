"""Extend only the fixed flow/volume rule. Never extend the market-state series."""
import gzip
import json
import subprocess
import numpy as np
import pandas as pd
from signals import HERE, D, START, STEP, ORIGIN, SLOT, inputs, hour_indicators
from execution import price, execute, metrics
from screen import csv


def extension():
    calls = json.loads(subprocess.check_output(['node',str(HERE/'replay.mjs')]))
    archive,bn,_,_,rates = inputs(90)
    p = pd.DataFrame(calls,columns=['i','side'])
    np.testing.assert_array_equal(p[p.i<365*D-12].to_numpy(),archive.to_numpy())
    pin = HERE.parent/'v22-hold/inputs'
    def candles(k):
        with gzip.open(pin/f'bn-{k}-5-1797638400000.json.gz') as src:
            q = np.array(json.load(src),float)
        np.testing.assert_array_equal(q[:,0],ORIGIN+np.arange(365*D,368*D)*STEP)
        return q
    tail = np.column_stack([candles('swap')[:,[0,1,2,3,4,5,7,9]],candles('idx')[:,4],candles('mark')[:,4]])
    full = np.vstack([bn,tail])
    assert (tail[:,7]>=0).all() and (tail[:,7]<=tail[:,5]).all()
    for j,r in enumerate(json.loads((HERE/'funding.json').read_text()),1):
        due = ORIGIN+365*D*STEP+j*SLOT
        assert abs(r['fundingTime']-due)<1000 and r['symbol']=='BTCUSDT'
        rates.loc[due,:]=dict(ts_ms=r['fundingTime'],rate=float(r['fundingRate']),mark=float(r['markPrice']))
    assert rates.index[-1]==ORIGIN+len(full)*STEP
    return p,full,rates


def main(out):
    p,full,rates = extension()
    a = hour_indicators(full)
    vol = pd.Series(full[:,5]).rolling(3).sum()
    flow = pd.Series(full[:,7]).rolling(3).sum()*2/vol-1
    ratio = vol/vol.shift(3).rolling(D).median()
    results = []
    for name,lo,hi in [('full',275,365),('post',365,368)]:
        ev = p.loc[(p.i>=lo*D)&(p.i+49<=hi*D)].reset_index(drop=True)
        i = ev.i.to_numpy()
        ok = (ratio.to_numpy()[i]>=1.5)&(ev.side.to_numpy()*flow.to_numpy()[i]>0)
        risk = np.clip(a.atr.to_numpy()[(i+1)//12-1],.005,.02)
        book = price(ev,full,rates,risk,'bracket')
        take = execute(book,ok)
        if name=='post':
            book['status'] = np.select([take,ok],['trade','occupied'],default='skip')
            book['volume_ratio'] = ratio.to_numpy()[i]
            book['signed_flow'] = ev.side.to_numpy()*flow.to_numpy()[i]
            csv(book,out/'post.csv')
        else:
            prev = pd.read_csv(out/'full-signals.csv')
            np.testing.assert_array_equal(prev.status=='trade',take)
            np.testing.assert_allclose(prev.net,book.net,rtol=0,atol=1e-7)
        for lab,allow in [('locked',ok),('all',np.ones(len(ok),bool))]:
            taken = execute(book,allow)
            stats = metrics(book,taken,allow)
            results.append(dict(period=name,rule=lab,**stats))
            print(name,lab,len(ev),'eligible',int(allow.sum()),'allowed',
                  stats['n'],'filled',round(stats['total'],2),'USDT')
    csv(results,out/'extended.csv')


if __name__=='__main__':
    import sys
    from pathlib import Path
    main(Path(sys.argv[1]))
