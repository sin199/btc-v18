from common import *
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from time import time
import sys
FOLDS=[(185,215),(215,245),(245,275),(275,365)]
def lag(a,n=1):return pd.Series(a).shift(n).to_numpy()
def roll(a,n,op='mean'):return getattr(pd.Series(a).rolling(n),op)().to_numpy()
def rel(x,y):return (x/y-1)*10000.
def features(b):
 t,o,h,l,c,v,q=b[:,:7].T
 r=rel(c,lag(c))
 rms=np.sqrt(roll(r*r,48))+.5
 tm=2*np.pi*((t+300000)%86400000)/86400000
 var=np.maximum(h-l,.1)
 volume=v/lag(roll(v,48))
 x=dict(sin=np.sin(tm),cos=np.cos(tm),weekend=((t//86400000+3)%7>=5)*1.,vol=rms,amount=np.log1p(volume),relVolume=np.log(v/np.mean([lag(v,D*j) for j in range(1,22)],axis=0)),w=rel(h,l)/rms)
 # Flip only signed covariates. All windows are backward-looking.
 y=dict(body=(c-o)/var,loc=(2*c-l-h)/var,impact=volume**.5*(2*c-l-h)/var)
 for j in (1,3,12,48,288):
  high=roll(h,j,'max');low=roll(l,j,'min');m=rel(c,lag(c,j))
  tag=str(j);x['abs'+tag]=abs(m);x['range'+tag]=rel(high,low)
  y['r'+tag]=m/rms
  if j>1:
   y['pos'+tag]=(2*c-low-high)/np.maximum(.1,high-low)
   y['eff'+tag]=m/(roll(abs(r),j,'sum')+.1)
   x['rms'+tag]=np.sqrt(roll(r*r,j))
   x['rv'+tag]=np.log(roll(q,j)/roll(q,288*7))
   y['vwap'+tag]=rel(c,roll(q,j)/roll(v,j))/rms
   y['imb'+tag]=roll((2*c-l-h)/var*q,j)/roll(q,j)
  if j in (12,48):
   y['sweep'+tag]=((l<lag(low))&(c>=lag(low))).astype(float)-((h>lag(high))&(c<=lag(high))).astype(float)
   y['br'+tag]=(np.maximum(0,rel(c,lag(high)))+np.minimum(0,rel(c,lag(low))))/rms
 for tag,a in [('basis',b[:,-2]),('mark',b[:,-1])]:
  z=rel(c,a);y[tag]=z;y[tag+'dev']=z-lag(roll(z,12));y[tag+'avg']=roll(z,6)
  x[tag+'sd']=roll(z,48,'std')
 y['reacc']=y['r3']-lag(y['r3'],3)
 x['jump']=np.sqrt(roll(r*r,3))/rms
 x['small']=x['range12']/lag(roll(x['range12'],7*288))
 s=np.column_stack(list(x.values()));a=np.column_stack(list(y.values()))
 assert np.isfinite(s[21*D:]).all() and np.isfinite(a[21*D:]).all()
 return s,a
def htf(b,i,n):
 # The last bar of each UTC interval becomes visible only when closed.
 close=pd.Series(b[n-1::n,4])
 fast=close.ewm(span=20,adjust=False).mean()
 slow=close.ewm(span=50,adjust=False).mean()
 sign=np.select([(close>fast)&(fast>slow),(close<fast)&(fast<slow)],[1,-1],0)
 return sign[(i+1)//n-1]
