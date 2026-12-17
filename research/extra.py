from evaluate import *
def extra():
 f=pd.read_csv('alerts.csv')
 sc=pd.read_csv('scores.csv',float_precision='round_trip')
 rows=[];sim=[];cl=[]
 for k in ['bn','okx']:
  b=load(k);x=events(b);c=b[:,4]
  ss=sc[sc.k==k];z=ss[ss.test].set_index('i')
  sel=[]
  for j,g in ss.groupby('seg'):
   cut=g[~g.test].sigma.quantile(.98)
   sel.extend(g[g.test&(g.sigma>=cut)].i.values)
  simple=cold(sel)
  for m in PRIMARY+['Vol','All']:
   no=m in ['Vol','All']
   if no:
    i=simple if m=='Vol' else z.index.to_numpy();s=np.ones(len(i),int)
   else:
    g=f[(f.k==k)&(f.method==m)&f.i.isin(z.index)]
    i=g.i.values;s=g.s.values
    assert np.isin(i,z.index).all()
    a=z.loc[i];up=a.c0.values/2048;dn=a.c1.values/2048
    same=np.where(s==1,up,dn);opp=np.where(s==1,dn,up)
    lag0=x.e.values[:,None]-i;d=x.d.values[:,None]
    v=x.end.values[:,None]
    ok=(lag0>=2)&(lag0<=12)&(x['first'].values[:,None]>i)&(d*rel(v,c[i])>=75-1e-8)&(d*rel(v,b[i+2,1])>=50-1e-8)
    real=(ok&(d==s)).any(0);bad=(ok&(d!=s)).any(0)
    sim.append(dict(k=k,method=m,n=len(i),hit=g.hit.sum(),same=real.sum(),opp=bad.sum(),frac=real.sum()/(real.sum()+bad.sum()),symSame=same.sum(),symOpp=opp.sum(),symFrac=same.sum()/(same.sum()+opp.sum()),acc=g.right.mean()))
   path=s[:,None]*rel(b[i[:,None]+np.arange(2,13),4],b[i+2,None,1])
   for bp in [50,100]:
    side,mins=firsthit(path,bp)
    if bp==50 and not no:assert np.array_equal(g['first'],side)
    if bp==50 and m in ['Vol','R15']:
     cl.append(pd.DataFrame(dict(k=k,method=m,i=i,t=(b[i,0]+300000).astype('int64'),s=s if not no else 0,first=side if not no else 0,move=side!=0,mins=mins)))
    for tag,keep in [('90',i>=A),('30',i>=335*D)]:
     w=side[keep];n=len(w);touch=(w!=0).sum();a=(w==1).sum();l=(w==-1).sum()
     rows.append(dict(k=k,method=m,days=tag,bp=bp,n=n,touch=touch,rate=touch/n,same=a if not no else None,opp=l if not no else None,none=n-touch,frac=a/touch if not no and touch else None))
 pd.DataFrame(rows).to_csv('forward.csv',index=False)
 pd.DataFrame(sim).to_csv('symmetry.csv',index=False)
 pd.concat(cl).to_csv('first.csv',index=False)
if __name__=='__main__':extra()
