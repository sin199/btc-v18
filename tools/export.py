from pathlib import Path
import sys,os,subprocess
base=Path(__file__).resolve().parents[1]
os.chdir(base/'research');sys.path.insert(0,str(Path.cwd()))
from simulate import *
out=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else base/'web'
out.mkdir(exist_ok=True,parents=True)
subprocess.run(['g++','-O3','-std=c++17','-shared','-fPIC','paths.cpp','-o','calc.so'],check=True)
# Store parameters while checking against the unchanged research estimator.
def params(X,tr,te,b):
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
 return f.predict_proba(scale(te))[:,1],rms,f.coef_[0]
def export(k,j):
 b=load(k);c=b[:,4];v,p,x,valid=factors(b,k);t=np.arange(N)
 tr=np.flatnonzero(valid&(t>=(j-90)*D)&(t+12<(j-30)*D))
 cal=np.flatnonzero(valid&(t>=(j-30)*D)&(t+12<j*D))
 ids=np.sort(np.random.default_rng(181500+j).choice(tr,1024,replace=False))
 past,sv,bank=makepaths(b,v,ids,cal);ct=native(past,sv,bank)
 until=T+j*D*300000
 model={'kind':'V18-R15','venue':k,'start':until,'expires':until+30*86400000,'bank':bank.tolist(),'ema':{}}
 for n in [12,48]:
  vals=pd.Series(c[n-1:j*D:n]);model['ema'][str(n)]=[float(vals.iloc[-1])]+[float(vals.ewm(span=span,adjust=False).mean().iloc[-1]) for span in [20,50]]
 for name,X in [('price',p),('full',x)]:
  prob,rms,w=params(X,tr,cal,b)
  assert np.allclose(prob,fit(X,tr,cal,b),rtol=1e-12,atol=1e-12)
  s=(ct[:,:2]+(2*prob[:,None]-1)*ct[:,2:])/2048
  model[name]={'rms':rms.tolist(),'w':w.tolist(),'cut':float(np.quantile(s.max(1),.98))}
 assert len(model['price']['w'])==37
 return model
for k in ['bn','okx']:
 mdl=export(k,365)
 (out/(k+'.json')).write_text(json.dumps(mdl,separators=(',',':'),allow_nan=False))
 # Fixed historical examples evaluated under the previous, time-consistent fold.
 b=load(k);v,p,x,valid=factors(b,k)
 q=pd.read_csv('ref/scores.csv')
 q=q[(q.k==k)&q.test&(q.seg==335)]
 rows=[]
 for r in pd.concat([q.iloc[::530],q.nlargest(2,'R15Up'),q.nlargest(2,'R15Dn')]).itertuples():
  i=r.i
  rows.append(dict(i=i,bars=np.delete(b[i-288:i+1],7,axis=1).tolist() if k=='bn' else b[i-288:i+1].tolist(),htf=p[i,-2:].tolist(),extra=x[i,37:].tolist(),price=[r.PriceUp,r.PriceDn],full=[r.R15Up,r.R15Dn]))
 (base/'tests'/(k+'-archive.json')).write_text(json.dumps(dict(model=export(k,335),rows=rows),separators=(',',':')))
 print(k,mdl['price']['cut'],mdl['full']['cut'])
a=pd.read_csv('ref/alerts.csv');a=a[a.method.isin(['R15','Price'])].sort_values('t',ascending=False)
data=[[r.k,r.method,int(r.t),int(r.s),r.close,r.end,bool(r.right),bool(r.hit),round(r.net,3)] for r in a.itertuples()]
(out/'archive.json').write_text(json.dumps(data,separators=(',',':')))
