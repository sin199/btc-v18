from common import *
def okxdata(b):
 a=np.full((N,5,12),np.nan);a[D*184:]=np.load('okx-minute.npz')['a']
 n,id0,id1,o,h,l,c,v,buy,largeBid,largeAsk,other=a.transpose(2,0,1)
 ids=((id1-id0+1==n).all(1))&((id1[:,:-1]+1==id0[:,1:]).all(1))
 valid=np.isfinite(a).all((1,2))&(n>0).all(1)&(v>0).all(1)&(v>=buy).all(1)
 same=(o[:,0]==b[:,1])&(h.max(1)==b[:,2])&(l.min(1)==b[:,3])&(c[:,-1]==b[:,4])
 qty=np.isclose(v.sum(1),b[:,5],rtol=1e-7,atol=1e-6)
 use=valid&ids&qty&same
 checks=pd.DataFrame(dict(i=np.arange(N),trades=n.sum(1),ok=use,ohlc=same,vol=qty,ids=ids,valid=valid))
 return v,buy,c,n,largeBid-largeAsk,use,checks
if __name__=='__main__':
 *_,q=okxdata(load('okx'));x=q.iloc[185*D:];print(x.sum());print(x.loc[~x.ok].head())
 x.to_csv('data-check.csv',index=False)
