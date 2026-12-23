"""Train and calibrate on matured past alerts, then freeze the actions."""
import json
from pathlib import Path
import subprocess
import sys

from scipy.special import expit
from sklearn.linear_model import LogisticRegression
from precision_inputs import HERE,KEY,FIELDS,all_inputs,np,pd,read

DAY=86400000
HOUR=3600000
SIDES=(1,-1)
GZIP=dict(method='gzip',mtime=0)
Z=1.6448536269514722


def pin(*names):
    for name in ('INPUTS',*names):
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=HERE,check=True)
    for folder,stages in [('labels-test',('RESULTS','PREDICTIONS','SCORING')),
                          ('payoff',('FORECASTS','RESULTS','AUDIT','EXTENSION','FOLLOWUP')),
                          ('wave',('RESULTS',)),
                          ('receipt-extension',('RESULTS',)),('delay-attribution',('RESULTS',))]:
        for n in stages:
            subprocess.run(['sha256sum','--quiet','-c',n+'.sha256'],cwd=HERE.parent/folder,check=True)


def transform(model,data):
    return ((data-np.array(model['mean']))/model['scale']).clip(-5,5)


def probability(model,data):
    p=expit(transform(model,data)@model['weights']+model['intercept'])
    return np.sign(p-.5).astype(int),np.maximum(p,1-p)


def wilson(correct,n):
    if not n:
        return None
    p=correct/n
    return float((p+Z**2/(2*n)-Z*np.sqrt((p*(1-p)+Z**2/(4*n))/n))/(1+Z**2/n))


def qualify(rec,sign,confidence,truth):
    options={}
    for s in SIDES:
        p=confidence[sign==s]
        cut=max(.52,float(np.quantile(p,.75))) if len(p) else 1.
        chosen=(sign==s)&(confidence>=cut)
        n=int(sum(chosen))
        wins=int(sum(truth[chosen]==s))
        floor=wilson(wins,n)
        enabled=n>=20 and wins/n>=.60 and floor>.5
        options[str(s)]=dict(cut=cut,n=n,right=wins,wilson=floor,enabled=enabled)
    return dict(**rec,gates=options)


def freeze_one(f):
    utc0=int(f.t.min())//DAY*DAY
    starts=range(utc0+300*DAY,int(f.t.max())+1,30*DAY)
    values=f[FIELDS].values
    result,models,cal_records=[],[],[]
    for t0 in starts:
        verify_from=t0-120*DAY
        first=verify_from-540*DAY
        tr=np.flatnonzero(f.t.ge(first)&(f.t+HOUR<verify_from)&f.truth.ne(0))
        ca=np.flatnonzero(f.t.ge(verify_from)&(f.t+HOUR<t0))
        te=np.flatnonzero(f.t.ge(t0)&f.t.lt(t0+30*DAY))
        if not len(te):
            continue
        assert len(tr) and len(ca) and f.t.iat[tr[-1]]+HOUR<verify_from<=f.t.iat[ca[0]]
        assert f.t.iat[ca[-1]]+HOUR<t0<=f.t.iat[te[0]]
        train=values[tr]
        mean=train.mean(axis=0)
        std=train.std(axis=0)
        scale=np.where(std>1e-12,std,1.)
        model=dict(venue=f.venue.iat[0],t0=t0,cal_from=verify_from,train_from=first,
                   mean=mean.tolist(),scale=scale.tolist(),train=len(tr),cal=len(ca),
                   last_train=int(f.t.iat[tr[-1]]),last_cal=int(f.t.iat[ca[-1]]),utc0=utc0)
        est=LogisticRegression(C=.05,solver='lbfgs',tol=1e-10,max_iter=1000)
        y=f.truth.values[tr]
        est.fit(transform(model,train),y>0)
        assert est.n_iter_[0]<1000
        model.update(weights=est.coef_[0].tolist(),intercept=float(est.intercept_[0]))
        sign,confidence=probability(model,values[ca])
        model=qualify(model,sign,confidence,f.truth.values[ca])
        a=f.iloc[te][KEY+['sample']].copy()
        a['block']=t0
        a['week']=(f.t.values[te]-utc0)//(7*DAY)
        a['vote'],a['confidence']=probability(model,values[te])
        a['high']=False
        a['verified']=False
        for s in SIDES:
            rec=model['gates'][str(s)]
            row=(a.vote==s)&(a.confidence>=rec['cut'])
            a.loc[row,'high']=True
            a.loc[row,'verified']=bool(rec['enabled'])
            cal_records.append(dict(venue=model['venue'],block=t0,side=s,**rec))
        models.append(model)
        result.append(a)
    return pd.concat(result,ignore_index=True),models,cal_records


def run(out):
    pin()
    f=all_inputs()
    out.mkdir(parents=True,exist_ok=False)
    result,models,cal=[],[],[]
    for _,g in f.groupby('venue',sort=False):
        a,b,c=freeze_one(g.reset_index(drop=True))
        result.append(a);models.extend(b);cal.extend(c)
        print(g.venue.iat[0],len(a),'high',sum(a.high),'verified',sum(a.verified),flush=True)
    pd.concat(result,ignore_index=True).to_csv(out/'actions.csv.gz',index=False,compression=GZIP)
    (out/'models.json').write_text(json.dumps(models,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n')
    pd.DataFrame(cal).to_csv(out/'calibration.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
