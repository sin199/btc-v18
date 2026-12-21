"""Frozen temporal split. Fit only on completed labels strictly before each boundary."""
from pathlib import Path
import csv,json,sys,subprocess
import numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression,Ridge
HERE=Path(__file__).resolve().parent
tape=Path(sys.argv[1])/'history.json'
F=300000
def utc(s):return int(pd.Timestamp(s,tz='UTC').timestamp()*1000)
split=utc('2026-07-01 05:00')
test=utc('2026-09-01 05:00')
m={}
def generate():
    return json.loads(subprocess.check_output(['node',HERE/'engine.cjs',tape],input=json.dumps(m).encode()))
raw=np.asarray(json.loads(tape.read_text())['five'])
times=raw[:,0].astype('int64')
closes=raw[:,4]
def training(left,right):
    a=np.asarray(generate())
    i=times.searchsorted(a[:,0].astype('int64'))
    use=(a[:,0]>=left)&(a[:,0]+10*F<right)&(i+10<len(times))
    a,i=a[use],i[use]
    ok=times[i+10]==a[:,0]+10*F
    a,i=a[ok],i[ok]
    assert (times[i+10]<right).all()
    y=np.log(closes[i+10]/closes[i+1])*1e4*a[:,2]/a[:,1]
    print(len(a),pd.to_datetime(a[-1,0],unit='ms'),(y>0).mean())
    return a[:,3:],y
def fit(x,y,edge=False):
    mu=x.mean(0);sd=x.std(0);sd[sd<1e-6]=1
    z=(x-mu)/sd
    model=Ridge(alpha=300) if edge else LogisticRegression(C=.025,max_iter=500)
    model.fit(z,np.clip(y,-4,4) if edge else (y>0).astype(int))
    w=model.coef_.ravel()/sd
    return dict(w=w.tolist(),b=float(np.asarray(model.intercept_).item()-w@mu))
x,y=training(0,split)
m['v15']=fit(x,y)
m['edge']=fit(x,y,True)
m['cut']=float(np.quantile(abs(x@np.array(m['v15']['w'])+m['v15']['b']),.8))
x,y=training(split,test)
m['v17']=fit(x,y)
(HERE/'weights.json').write_text(json.dumps(m,indent=2)+'\n')
frames=generate()
rows=[]
for j in range(3):
    prev=0
    for r in frames:
        s=r['s'][j]
        if s and s!=prev and r['t']>=test and r['from'][j]==r['t']:
            i=int(times.searchsorted(r['t']))
            for delay in [5,15]:
                for duration in [30,45,60]:
                    a=i+delay//5;b=a+duration//5
                    valid=b<len(times) and times[b]==times[i]+(b-i)*F
                    pnl=round(s*(closes[b]-closes[a]),6) if valid else None
                    rows.append(dict(t=r['t'],model=15+j,s=s,delay=delay,minutes=duration,
                                     hit=int(pnl>0) if valid else None,usd=pnl))
        prev=s
q=pd.DataFrame(rows)
q.to_csv(HERE/'calls.csv',index=False)
def metrics(a):
    g=a.groupby(['model','s','delay','minutes']).agg(calls=('hit','size'),scored=('hit','count'),
     correct=('hit','sum'),accuracy=('hit','mean'),mean_usd=('usd','mean')).reset_index()
    g['net050']=g.mean_usd-.5;g['net100']=g.mean_usd-1
    return g
scores=pd.concat([metrics(q.assign(s=0)),metrics(q)],ignore_index=True)
scores.to_csv(HERE/'scores.csv',index=False,float_format='%.7g')
print(scores.query('s==0 and delay==5').round(3).to_string(index=False))
