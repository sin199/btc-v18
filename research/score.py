from train import *
from sklearn.metrics import roc_auc_score,average_precision_score
A=275*D
def events(b):
 c=b[:,4]
 r=rel(c,lag(c,12))
 shock=np.where(abs(r)>=100-1e-8,np.sign(r),0)
 event=shock.copy()
 for j in range(1,13):event[lag(shock,j)==shock]=0
 e=np.flatnonzero(event);e=e[e>=A+12];s=event[e].astype(int)
 hist=c[e[:,None]+np.arange(-11,1)]
 first=e-11+(s[:,None]*rel(hist,c[e-12,None])>=25-1e-8).argmax(1)
 return pd.DataFrame(dict(e=e,day=e//D,d=s,t=(b[e,0]+300000).astype('int64'),start=c[e-12],end=c[e],move=r[e],first=first,window=(first-e+12)*5))
def cold(ix):
 use=[];start=-10
 for j in ix:
  if j>start+6:use.append(j);start=j
 return np.array(use,int)
def firsthit(m,cut=50):
 first=np.where(abs(m)>=cut-1e-8,np.arange(1,1+m.shape[1]),999).min(1)
 return np.where(first<999,np.sign(m[np.arange(len(m)),np.minimum(m.shape[1]-1,first-1)]),0).astype(int),np.where(first<999,(first+1)*5,np.nan)
def ledger(b,ii,s):
 i=np.asarray(ii,int);s=np.asarray(s,int)
 assert (np.diff(i)>0).all() and (abs(s)==1).all() and (i>=A).all() and (i+12<N).all()
 c=b[i,4];entry=b[i+2,1];end=b[i+12,4]
 raw=s*rel(end,entry);net=raw-10*(1+end/entry)
 path=b[i[:,None]+np.arange(2,13),4]
 m=s[:,None]*rel(path,entry[:,None]);gain=m-10*(1+path/entry[:,None])
 side,minutes=firsthit(m)
 v=np.where(m>=50-1e-8,np.arange(11),99).min(1)<np.where(m<=-25+1e-8,np.arange(11),99).min(1)
 return pd.DataFrame(dict(i=i,day=i//D,t=(b[i,0]+300000).astype('int64'),s=s,close=c,entry=entry,end=end,right=(s*(end-c)>0),delayedRight=raw>0,first=side,mins=minutes,positive=net>0,gross=raw,net=net,pre=s*rel(entry,c),best=np.maximum(m.max(1),0),worst=np.maximum((-m).max(1),0),ever=(gain.max(1)>0),held=v&(raw>=30-1e-8),absMove=np.abs(rel(end,entry))))
def pairing(b,x,g):
 x=x.copy();i=g.i.values;s=g.s.values
 lag0=x.e.values[:,None]-i;d=x.d.values[:,None]
 v=x.end.values[:,None]
 pre=(lag0>=2)&(lag0<=12)&(x['first'].values[:,None]>i)
 before=pre&(d*rel(v,b[i,4])>=75-1e-8)
 eligible=before&(d*rel(v,b[i+2,1])>=50-1e-8)
 for name,mask in [('timed',eligible),('hit',eligible&(s==d))]:
  used=np.zeros(len(i),bool);ev=np.zeros(len(x),bool);lead=np.full(len(x),np.nan);tm=np.full(len(x),np.nan);end=np.full(len(i),np.nan)
  for j,cand in enumerate(mask):
   y=np.flatnonzero(cand&~used)
   if not len(y):continue
   a=y[0];used[a]=True;ev[j]=True;lead[j]=lag0[j,a]*5;tm[j]=g.t.iloc[a];end[a]=x.t.iloc[j]
  g[name]=used;g[name+'T']=end;x[name]=ev;x[name+'T']=tm;x[name+'Lead']=lead
 x['reason']=np.select([x.hit,(eligible&(s==d)).any(1),eligible.any(1),before.any(1),pre.any(1),((lag0>=2)&(lag0<=12)).any(1)],['hit','used','wrong','delay','space','late'],'absent')
 return x
def ratio(x,y):return x/y if y else np.nan
def stats(g,ne):
 n=len(g);hit=g.hit.sum();v=g['first'];go=(v!=0).sum()
 return dict(n=n,days=g.day.nunique(),long=(g.s>0).sum(),short=(g.s<0).sum(),events=ne,timed=g.timed.sum(),hits=hit,recall=ratio(hit,ne),precision=ratio(hit,n),f=ratio(2*hit,ne+n),right=g.right.sum(),acc=g.right.mean(),later=g.delayedRight.mean(),touch=go,reach=ratio(go,n),win=(v==1).sum(),lose=(v==-1).sum(),none=n-go,which=ratio((v==1).sum(),go),bal=v.mean(),ever=g.ever.sum(),pos=g.positive.sum(),positive=g.positive.mean(),hold=g.held.sum(),net=g.net.mean(),gross=g.gross.mean(),mid=g.net.median(),best=g.best.median(),worst=g.worst.median(),absMove=g.absMove.mean(),pre=g.pre.mean())
