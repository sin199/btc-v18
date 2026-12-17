from score import *
from integrity import okxdata
import ctypes as ct,subprocess
from numpy.ctypeslib import ndpointer
from concurrent.futures import ProcessPoolExecutor
def native(past,v,bank):
 f=ct.CDLL(str(Path('calc.so').resolve())).run
 f.argtypes=[ct.c_int,ct.c_int]+[ndpointer(np.float64,flags='C_CONTIGUOUS')]*3+[ndpointer(np.int32,flags='C_CONTIGUOUS')]
 f.restype=None
 z=np.zeros((len(v),4),np.int32)
 assert past.shape==(len(v),24) and bank.shape[1]==13 and np.isfinite(past).all() and np.isfinite(bank).all() and (v>0).all()
 f(len(v),len(bank),*(np.ascontiguousarray(x,dtype='float64') for x in (past,v,bank)),z)
 return z
def factors(b,k):
 i=np.arange(N);c=b[:,4];r=np.log(c/lag(c))
 sigma=np.sqrt(.5*(roll(r*r,12)+roll(r*r,288)))
 _,x=features(b);p=np.column_stack([x,htf(b,i,12),htf(b,i,48)])
 if k=='bn':
  z=np.load('minute.npz');v,buy,close=z['v'],z['buy'],z['c']
  assert np.allclose(v.sum(1),b[:,5]) and np.allclose(buy.sum(1),b[:,7]) and np.array_equal(close[:,-1],c)
  ok=(v>0).all(1)&(buy>=0).all(1)&(buy<=v).all(1)
  d=pd.read_csv('depth.csv');m=pd.read_csv('micro.csv')
  extra=[]
  for a,h in [(m.bid,m.ask),(m.bid1,m.ask1),(d.bid0,d.ask0),(d.bid1,d.ask1)]:
   bal=(a-h)/(a+h)
   extra.extend([bal,bal-lag(bal,3)])
  extra.extend([np.log(d.bid1/d.bid0)-np.log(d.ask1/d.ask0)])
 else:
  v,buy,close,count,big,ok,_=okxdata(b)
  extra=[big.sum(1)/b[:,5]]
 dv=np.where(ok,2*buy.sum(1)-v.sum(1),np.nan)
 for n in [1,3,6]:
  f=roll(dv,n,'sum')/roll(b[:,5],n,'sum')
  extra.extend([f,f-lag(f,n),rel(c,lag(c,n))/(abs(f)+.05)])
 late=(2*buy[:,3:]-v[:,3:]).sum(1)/v[:,3:].sum(1)
 early=(2*buy[:,:3]-v[:,:3]).sum(1)/v[:,:3].sum(1)
 full=np.column_stack([p,*extra,late,early,late-early,rel(c,close[:,2])])
 valid=ok&np.isfinite(full).all(1)&(sigma>0)
 return sigma,p,full,valid
def fit(X,tr,te,b):
 def scale(ix):return np.clip(X[ix]/rms,-5,5)
 rms=np.maximum(1e-10,np.sqrt(np.mean(X[tr]**2,0)))
 s=np.sign(b[tr+12,4]-b[tr+2,1])
 x=scale(tr)
 y=np.r_[s>=0,s<0].astype(int)
 f=LogisticRegression(C=.001,fit_intercept=False,max_iter=500,tol=1e-9,random_state=1815)
 # Split each tied outcome equally across both labels at each orientation.
 zeros=np.flatnonzero(s==0)
 xs=np.vstack([x,-x,x[zeros],-x[zeros]])
 w=np.where(s==0,.25,.5)
 target=np.r_[y,np.zeros(len(zeros)),np.ones(len(zeros))]
 f.fit(xs,target,sample_weight=np.r_[w,w,w[zeros],w[zeros]])
 assert f.n_iter_[0]<500
 return f.predict_proba(scale(te))[:,1]
def makepaths(b,sigma,ids,ix):
 c=b[:,4]
 paths=np.column_stack([c[ids[:,None]+np.arange(1,13)],b[ids+2,1]])
 bank=np.log(paths/c[ids,None])/sigma[ids,None]
 past=np.log(c[ix[:,None]+np.arange(-23,1)]/c[ix,None])
 return past,sigma[ix],bank
def task(k):
 b=load(k);v,p,x,valid=factors(b,k);t=np.arange(N)
 tabs=[];summ=[];banks=[]
 for j in [275,305,335]:
  tr=np.flatnonzero(valid&(t>=(j-90)*D)&(t+12<(j-30)*D))
  cal=np.flatnonzero(valid&(t>=(j-30)*D)&(t+12<j*D))
  te=np.flatnonzero(valid&(t>=j*D)&(t<(j+30)*D)&(t+12<N))
  ix=np.r_[cal,te]
  assert tr[-1]+12<cal[0] and cal[-1]+12<te[0]
  rng=np.random.default_rng(181500+j)
  ids=np.sort(rng.choice(tr,1024,replace=False))
  banks.append(pd.DataFrame(dict(k=k,seg=j,i=ids)))
  paths=makepaths(b,v,ids,ix)
  counts=native(*paths)
  z=pd.DataFrame(dict(k=k,i=ix,seg=j,test=ix>=te[0],sigma=v[ix]))
  for n in range(4):z['c'+str(n)]=counts[:,n]
  for label,prob in [('Neutral',np.full(len(ix),.5)),('Price',fit(p,tr,ix,b)),('R15',fit(x,tr,ix,b))]:
   z[label+'p']=prob
   s=(counts[:,:2]+(2*prob[:,None]-1)*counts[:,2:])/2048
   assert s.min()>=-1e-10 and s.max()<=1+1e-10
   cut=np.quantile(s[:len(cal)].max(1),.98)
   z[label+'Up']=s[:,0];z[label+'Dn']=s[:,1];z[label+'Cut']=cut
   summ.append(dict(k=k,seg=j,method=label,train=len(tr),cal=len(cal),test=len(te),excluded=min(N-12,(j+30)*D)-j*D-len(te),trainLast=tr[-1]+12,calFirst=cal[0],calLast=cal[-1]+12,testFirst=te[0],cut=cut,upMax=s[len(cal):,0].max(),dnMax=s[len(cal):,1].max()))
  tabs.append(z)
  print(k,j,len(te),flush=True)
 return pd.concat(tabs),pd.DataFrame(summ),pd.concat(banks)
def build():
 subprocess.run(['g++','-O3','-std=c++17','-fPIC','-shared','paths.cpp','-o','calc.so'],check=True)
 with ProcessPoolExecutor(2) as pool:r=list(pool.map(task,['bn','okx']))
 for j,n in enumerate(['scores','folds','banks']):pd.concat([v[j] for v in r]).to_csv(n+'.csv',index=False)
if __name__=='__main__':build()
