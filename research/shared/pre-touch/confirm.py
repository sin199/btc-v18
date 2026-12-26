"""Freeze an alert at the close of the first touching candle. No post-confirmation filters."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from forecast import PACK,cents,schedule
from market import ROOT,MIN,START,read
from prepare import TEST


def capture(book,p):
    records=[]
    high,low,close=cents(p[:,[2,3,4]]).T
    for row in book.itertuples():
        level=row.H if row.a>0 else row.L
        state='expires'
        stamp=0
        detected=-1
        outside=0
        for ix in range(row.i,row.i+32):
            if p[ix,5]<=0:
                state='missing'
                break
            if (high[ix]>=level if row.a>0 else low[ix]<=level):
                detected=ix-row.i
                if detected<7:
                    state='early'
                else:
                    state='ready'
                    stamp=START+(ix+1)*MIN
                    outside=int((close[ix]-level)*row.a>=0)
                break
        records.append((row.t,row.a,level,row.M_side,row.C,state,detected,stamp,outside))
    z=pd.DataFrame(records,columns=['t','side','line','prior','watch','state','wait','u','outside'])
    z['C']=((z.watch==1)&(z.state=='ready')).astype(int)
    z=z.sort_values(['u','t'],kind='stable')
    z['C60']=schedule(z.u.values,z.C.values==1)
    z['All60']=schedule(z.u.values,z.state.values=='ready')
    return z.sort_values('t').reset_index(drop=True)


if __name__=='__main__':
    assert __debug__
    b=pd.read_csv(ROOT/'calls.csv.gz',usecols=['t','i','H','L','a','M_side'])
    c=pd.read_csv(ROOT/'cross-calls.csv.gz',usecols=['t','C'])
    assert b.t.equals(c.t)
    a=capture(b.join(c[['C']]).loc[b.t>=TEST],read(Path(sys.argv[1])/'raw','perp'))
    a.to_csv(Path(sys.argv[2]),mode='x',compression=PACK,index=False)
    print(pd.crosstab(a.watch,a.state))
    print((a[['C','C60','All60']]==1).sum().to_dict())
