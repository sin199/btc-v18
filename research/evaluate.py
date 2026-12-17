from score import *
from collections import OrderedDict
PRIMARY=['R9','R13','R14','Mirror','Neutral','Price','R15']
def weights():
 rng=np.random.default_rng(15815)
 ids=((rng.integers(0,90,(10000,13))[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
 w=np.zeros((10000,90))
 np.add.at(w,(np.arange(10000)[:,None],ids),1)
 return w
def summarize(g,x):
 res=stats(g,len(x))
 for v,s in [('up',1),('dn',-1)]:
  d=x[x.d==s];a=g[g.s==s]
  res.update({v+'Events':len(d),v+'Hits':d.hit.sum(),v+'Rec':ratio(d.hit.sum(),len(d)),v+'Acc':a.right.mean(),v+'Net':a.net.mean()})
 res.update(lead=x.hitLead.median(),timedPct=ratio(res['hits'],res['timed']))
 return res
def boot(g,x,w):
 def cnt(q,col=None):return w@np.bincount(q.day.to_numpy()-275,weights=None if col is None else q[col],minlength=90)
 def frac(a,b):return np.divide(a,b,where=b>0,out=np.full(len(w),np.nan))
 n=cnt(g)
 return dict(upRec=frac(cnt(x[x.d==1],'hit'),cnt(x[x.d==1])),dnRec=frac(cnt(x[x.d==-1],'hit'),cnt(x[x.d==-1])),f=2*cnt(g,'hit')/(cnt(x)+n),acc=frac(cnt(g,'right'),n),net=frac(cnt(g,'net'),n),later=frac(cnt(g,'delayedRight'),n))
def evaluate():
 pri=pd.read_csv('ref.csv');raw=pd.read_csv('scores.csv',float_precision='round_trip')
 w=weights();out={j:[] for j in ['summary','periods','changes','tests','errors','opposed','brier','miss','delay']}
 ll=[];ee=[]
 for k in ['bn','okx']:
  b=load(k);x=events(b);z=raw[(raw.k==k)&raw.test].set_index('i')
  assert z.index.is_unique
  methods=OrderedDict()
  for name,g in pri[pri.k==k].groupby('method',sort=False):
   methods[name]=(g.i.values,g.s.values)
  for name in ['Neutral','Price','R15']:
   up=z[name+'Up'];dn=z[name+'Dn'];d=up-dn
   ix=cold(z.index[(np.maximum(up,dn)>=z[name+'Cut'])&(d!=0)])
   methods[name]=(ix,np.sign(d[ix].values))
  for name in ['R9','R13','R14','Mirror','Neutral','R15']:
   i,s=methods[name];keep=np.isin(i,z.index);i=i[keep];s=s[keep];sk=z.loc[i]
   for key,side in [('base',s),('sym',np.sign(sk.NeutralUp-sk.NeutralDn).values),('path',np.sign(sk.R15Up-sk.R15Dn).values),('dir',np.sign(sk.R15p-.5).values)]:
    methods[name+'_'+key]=(i,np.where(side==0,s,side))
  scores={};sets={};evs={};bb={}
  for name,(i,s) in methods.items():
   u=ledger(b,i,s);a=pairing(b,x,u);sets[name]=u;evs[name]=a
   if name in pri.method.unique():
    old=pri[(pri.k==k)&(pri.method==name)]
    for col in ['close','net','hit','right']:assert np.allclose(u[col],old[col]),(name,col)
   res=summarize(u,a);scores[name]=res
   out['summary'].append(dict(k=k,method=name,**res))
   if name not in PRIMARY:continue
   bb[name]=boot(u,a,w)
   for j in [275,305,335]:
    q=u[u.day.between(j,j+29)]
    y=a[a.day.between(j,j+29)]
    out['periods'].append(dict(k=k,method=name,seg=j,n=len(q),long=(q.s>0).sum(),short=(q.s<0).sum(),acc=q.right.mean(),later=q.delayedRight.mean(),net=q.net.mean(),hits=q.hit.sum(),upHits=(q.hit&(q.s==1)).sum(),dnHits=(q.hit&(q.s==-1)).sum(),events=len(y)))
   ll.append(u.assign(k=k,method=name));ee.append(a.assign(k=k,method=name))
   for tag,num in a.reason.value_counts().items():out['miss'].append(dict(k=k,method=name,reason=tag,n=num))
   if name in ['R15','Neutral','Price']:
    for j in [0,1,2]:
     r=b[i+j+1,1];end=b[i+12,4]
     gross=s*rel(end,r)
     for fee in [0,2,5,10]:
      net=gross-fee*(1+end/r)
      out['delay'].append(dict(k=k,method=name,wait=j*5,fee=fee,acc=(gross>0).mean(),net=net.mean(),pos=(net>0).mean(),n=len(i)))
    for tag,q in [('correct',u[u.right]),('wrong',u[~u.right]),('early',u[u.hit]),('miss',u[~u.hit])]:
     out['errors'].append(dict(k=k,method=name,group=tag,n=len(q),right=q.right.sum(),hits=q.hit.sum(),later=q.delayedRight.sum(),net=q.net.mean(),pos=q.positive.sum()))
  for name in ['R9','R13','R14','Mirror','Neutral','Price']:
   for side in [1,-1]:
    sel=x.d==side;old=evs[name].hit[sel];new=evs['R15'].hit[sel]
    out['changes'].append(dict(k=k,ref=name,side=side,events=sel.sum(),both=(new&old).sum(),new=(new&~old).sum(),lost=(~new&old).sum(),neither=(~old&~new).sum()))
  for metric,ref in [('upRec','R14'),('dnRec','R14'),('f','R9'),('acc','R13'),('net',None)]+[(m,r) for r in ['Neutral','Price'] for m in ['f','acc','later','net']]:
   p=scores['R15'][metric]-(scores[ref][metric] if ref else 0)
   values=bb['R15'][metric]-(bb[ref][metric] if ref else 0)
   main=ref not in ['Neutral','Price']
   q=.0025 if main else .025;lo,hi=np.nanquantile(values,[q,1-q]);n=np.isfinite(values).sum()
   out['tests'].append(dict(k=k,metric=metric,ref=ref or '0',main=main,diff=p,lo=lo,hi=hi,valid=n,passed=(n>=9900 and lo>0) if main else None))
  for name in ['R15','Neutral','R9','R14','Mirror','R13']:
   base=sets[name+'_base'];q=sets[name+'_dir'];assert np.array_equal(q.i,base.i)
   for tag,sel in [('same',q.s==base.s),('opposite',q.s!=base.s)]:
    g=base[sel]
    out['opposed'].append(dict(k=k,method=name,group=tag,n=len(g),early=g.hit.sum(),right=g.right.sum(),later=g.delayedRight.sum(),net=g.net.mean()))
  for name in ['Neutral','Price','R15']:
   for tag,ii in [('all',z.index.to_numpy()),('R15',sets['R15'].i.values),('Neutral',sets['Neutral'].i.values)]:
    y=(b[ii+12,4]>b[ii+2,1]).astype(float)
    p=z.loc[ii,name+'p'].values
    out['brier'].append(dict(k=k,method=name,group=tag,n=len(ii),rate=y.mean(),brier=np.mean((y-p)**2),auc=roc_auc_score(y,p),avg=p.mean()))
 for j,q in out.items():pd.DataFrame(q).to_csv(j+'.csv',index=False)
 pd.concat(ll).to_csv('alerts.csv',index=False)
 pd.concat(ee).to_csv('events.csv',index=False)
if __name__=='__main__':evaluate()
