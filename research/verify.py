from simulate import *
# Independent implementation on levels. It does not use the C++ shock flags.
def brute(hist,scale,bank):
 f=np.vstack([bank,-bank])
 future=np.exp(scale*f)
 path=np.hstack([np.tile(np.exp(hist),(len(f),1)),future[:,:12]])
 anchor=path[:,:-12]
 er=(path[:,12:]/anchor-1)*10000
 box=[]
 for side in (1,-1):
  eligible=np.zeros(len(f),bool)
  for n in range(2,13):
   t=23+n;h=t-12
   trigger=side*er[:,h]>=100-1e-8
   isolated=(side*er[:,h-12:h]<100-1e-8).all(1)
   early=(side*10000*(path[:,h:24]/path[:,h,None]-1)<25-1e-8).all(1)
   space=side*10000*(path[:,t]-1)>=75-1e-8
   delayed=side*10000*(path[:,t]/future[:,-1]-1)>=50-1e-8
   eligible|=trigger&isolated&early&space&delayed
  box.append(eligible)
 mat=np.column_stack(box).astype(int)
 return np.r_[mat.sum(0),np.sign(future[:,11]-future[:,12])@mat]
def run():
 logs=pd.read_csv('alerts.csv');et=pd.read_csv('events.csv');banks=pd.read_csv('banks.csv')
 s=pd.read_csv('scores.csv',float_precision='round_trip')
 count=0;paths=0
 for k in ['bn','okx']:
  b=load(k);c=b[:,4];z=s[s.k==k];x=et[(et.k==k)&(et.method=='R15')]
  # Independently identify all timestamp/side pairs from rolling 1 h returns.
  change=np.r_[np.zeros(12),np.diff(np.lib.stride_tricks.sliding_window_view(c,13)[:,[0,12]],axis=1)[:,0]/c[:-12]]
  pairs=[]
  for i in range(A+12,N):
   if abs(change[i])<.01-1e-12: continue
   sign=int(np.sign(change[i]))
   if (change[i-12:i]*sign>=.01-1e-12).any():continue
   pairs.append((i,sign))
  assert pairs==list(zip(x.e,x.d))
  for name,g in logs[logs.k==k].groupby('method'):
   i=g.i.values;d=g.s.values;en=b[i+2,1];end=c[i+12]
   assert np.array_equal(c[i],g.close) and np.array_equal(en,g.entry) and np.array_equal(end,g.end)
   assert np.array_equal(g.right,d*(end-c[i])>0)
   assert np.allclose(((end-en)*d-.001*(end+en))/en*10000,g.net)
   picked=set()
   for e,a in pairs:
    pre=np.flatnonzero((c[e-11:e+1]-c[e-12])*a>=c[e-12]*(.0025-1e-12))[0]+e-11
    for j in np.flatnonzero((i>=e-12)&(i<=e-2)&(d==a)&(i<pre)):
     if j in picked or a*(c[e]-c[i[j]])<c[i[j]]*(.0075-1e-12) or a*(c[e]-en[j])<en[j]*(.005-1e-12):continue
     picked.add(j);break
   assert sorted(picked)==np.flatnonzero(g.hit).tolist()
   count+=len(i)
  sigma,price,F,valid=factors(b,k)
  # Change future prices and verify the feature vectors still agree at each cutoff.
  for j in [275,305,335]:
   ids=banks[(banks.k==k)&(banks.seg==j)].i.values
   assert len(np.unique(ids))==1024 and ids.min()>=(j-90)*D and ids.max()+12<(j-30)*D
   q=z[z.seg==j]
   assert q[q.test].i.min()>q[~q.test].i.max()+12
   idx=np.unique(np.r_[0,len(q)-1,np.argmax(q.sigma),np.argmax(q.R15Up),np.argmax(q.R15Dn),np.random.default_rng(j).integers(0,len(q),8)])
   test=q.iloc[idx]
   past,vol,bank=makepaths(b,sigma,ids,test.i.values)
   target=np.vstack([brute(h,v,bank) for h,v in zip(past,vol)])
   assert np.array_equal(target,test[['c0','c1','c2','c3']].to_numpy())
   paths+=len(idx)*2048
   stop=j*D+100
   alt=b.copy();alt[stop+1:,1:4]*=1.01;alt[stop+1:,-2:]*=.99
   sv,pp,xx,ok=factors(alt,k)
   assert np.array_equal(ok[:stop+1],valid[:stop+1]) and np.allclose(xx[:stop+1],F[:stop+1],equal_nan=True)
  for name in ['R15','Neutral','Price']:
   taken=[];ds=[];last=-1
   for j,g in z.groupby('seg'):
    case=g[g.test];cal=g[~g.test]
    cut=np.quantile(np.maximum(cal[name+'Up'],cal[name+'Dn']),.98)
    for ii,up,dn in zip(case.i,case[name+'Up'],case[name+'Dn']):
     if ii-last<=6 or up==dn or max(up,dn)<cut:continue
     taken.append(ii);ds.append(1 if up>dn else -1);last=ii
   a=logs[(logs.method==name)&(logs.k==k)]
   assert taken==a.i.tolist() and ds==a.s.tolist()
 print('PASS',count,'alerts checked;',paths,'paired-set scenarios checked independently')
if __name__=='__main__':run()
