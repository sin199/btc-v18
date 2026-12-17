import os
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
from sklearn.linear_model import LogisticRegression
import json,numpy as np,pandas as pd
from pathlib import Path
modeldir=Path('fit')
modeldir.mkdir(exist_ok=True)
def train(k,q):
 X=np.stack(q.vector);mu=X.mean(0);sd=np.maximum(.05,X.std(0))
 def head(y):
  fit=LogisticRegression(C=.003,max_iter=1000,tol=1e-9).fit((X-mu)/sd,y)
  w=fit.coef_[0]/sd
  return {'w':w.round(12).tolist(),'b':float(np.round(fit.intercept_[0]-w@mu,12))}
 return dict(venue=k,version='17.1',direction=head(q.ok),failure=head(q.hit),riskBase=float(np.log(q.hit.mean()/(1-q.hit.mean()))),trainedThrough=int(q.due.max()),samples=len(q))
for k in ['bn','okx']:
 q=pd.DataFrame(json.load(open(k+'.json')))
 all=[]
 for a in [185,215,245,275]:
  old=q[(q.fold<a)&q.valid].copy();test=q[q.fold==a].copy()
  assert old.due.max()<test.t.min()
  model=train(k,old)
  if a==275:
   (modeldir/('v17-'+k+'.json')).write_text(json.dumps(model,separators=(',',':'))+'\n')
  def calc(key):
   spec=model[key];return np.stack(test.vector)@np.array(spec['w'])+spec['b']
  test['dir']=calc('direction');test['danger']=calc('failure')-model['riskBase']
  test['passDir']=test.valid&(test.dir>0)
  test['kept']=test.valid&(test.dir>0)&(test.danger<.32)
  test['risk']=test.valid&(test.danger>=.32)
  test['part']=np.where(test.fold<275,'earlier','recent')
  all.append(test.drop(columns=['vector']))
 e=pd.concat(all)
 e.to_csv(k+'-replay.csv',index=False)
 print(k,'fit',model['samples'])
 for label,frame in e.groupby('part'):
  print(label,len(frame),len(frame[~frame.valid]))
  for title,j in [('eligible',frame.valid),('passDir',frame.passDir),('extra risk filter',frame.kept),('pullback',frame.passDir&(frame.move<0)),('risk',frame.risk)]:
   a=frame[j];print(title,len(a),a.ok.sum(),round(a.ok.mean(),4),round(a.openOk.mean(),4),round(a.laterOk.mean(),4),'hit',round(a.hit.mean(),4),'bp',round(a.net.mean(),2))
