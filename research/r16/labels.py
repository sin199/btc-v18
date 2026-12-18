import numpy as np
F=300000
def labels(b):
    n=len(b); r=np.full(n,np.nan); v=r.copy(); d=r.copy(); old=r.copy(); first=r.copy(); touch100=r.copy(); first100=r.copy(); entry=r.copy(); end=r.copy()
    if n<=12:return dict(r=r,v=v,d=d,old=old,first=first,touch100=touch100,first100=first100,entry=entry,end=end)
    i=np.arange(n-12); path=b[i[:,None]+np.arange(2,13),4]; e=b[i+2,1]
    ok=np.isfinite(b[i,4])&np.isfinite(e)&(e>0)&np.isfinite(path).all(1)
    i=i[ok]; path=path[ok]; e=e[ok]; ret=10000*(path/e[:,None]-1); rr=ret[:,-1]
    r[i]=rr; d[i]=np.where(rr>0,1,np.where(rr<0,0,.5)); v[i]=(abs(ret)>=50-1e-8).any(1)
    hit=abs(ret)>=50-1e-8; j=hit.argmax(1)
    first[i]=np.where(hit.any(1),np.sign(ret[np.arange(len(i)),j]),0)
    hit100=abs(ret)>=100-1e-8; j=hit100.argmax(1);touch100[i]=hit100.any(1);first100[i]=np.where(hit100.any(1),np.sign(ret[np.arange(len(i)),j]),0)
    old[i]=np.sign(path[:,-1]-b[i,4]); entry[i]=e; end[i]=path[:,-1]
    return dict(r=r,v=v,d=d,old=old,first=first,touch100=touch100,first100=first100,entry=entry,end=end)
def net(r,entry,end,side,fee=10):
    return side*r-fee*(1+end/entry)
def brier(p,y):
    return y*(1-p)**2+(1-y)*p**2
def right(p,y):
    return ((p>=.5)&(y==1))|((p<.5)&(y==0))
