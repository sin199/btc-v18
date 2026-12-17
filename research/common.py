import os
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
from pathlib import Path
import numpy as np,pandas as pd,json
D=288;N=D*365;T=1765843200000
def load(k):
 b=np.fromfile('binance.bin' if k=='bn' else 'okx.bin',dtype='<f8').reshape(N,-1)
 assert np.array_equal(b[:,0],T+300000*np.arange(N)) and b.shape[1]==(10 if k=='bn' else 9)
 return b
def weights(days,block):
 n=len(days);rng=np.random.default_rng(181702)
 ids=((rng.integers(0,n,(10000,(n+block-1)//block))[:,:,None]+np.arange(block))%n).reshape(10000,-1)[:,:n]
 w=np.zeros((10000,n))
 np.add.at(w,(np.arange(10000)[:,None],ids),1)
 def means(tab,col):
  e=tab[['day',col]].dropna().groupby('day')[col].agg(['sum','size']).reindex(days,fill_value=0)
  bot=w@e['size'].values
  return np.divide(w@e['sum'].values,bot,out=np.full(len(w),np.nan),where=bot>0)
 return means
def ci(a):
 return np.nanquantile(a,[.00625,.99375])
def outcome(q,p,s):
 raw=s*(q/p-1)*1e4
 return np.where(np.isfinite(p),(s*(q-p)>0).astype(float),np.nan),raw,raw-10*(1+q/p)
def clock(t):
 return pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m-%d') if np.isscalar(t) else ''
