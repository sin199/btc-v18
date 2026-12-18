"""PD-06. Export decisions separately from the evaluation."""
from pathlib import Path
import sys
import argparse
import subprocess
HERE = Path(__file__).resolve().parent
PREV = HERE.parent/'pd05-split'
sys.path.insert(0,str(PREV))
from split import matrix,targets,np,pd,D,tapes,SIGNS


def fit(x,p):
    """Same PD-05 penalized objective. Converge by gradient rather than change in loss."""
    from scipy.special import expit
    y = (p>0).astype(float)
    assert 0<y.sum()<len(y)
    w = .5*(p/p.sum()+(1-y)/(1-y).sum())
    penalty = np.diag([0.]+[.1]*(x.shape[1]-1))
    beta = np.zeros(x.shape[1])
    for _ in range(50):
        q = expit(x@beta)
        grad = x.T@(w*(q-y))+penalty@beta
        if max(abs(grad))<1e-12:
            return beta
        hess = (x.T*(w*q*(1-q)))@x+penalty
        beta -= np.linalg.solve(hess,grad)
    raise RuntimeError('PD-06 Newton solve failed')


def check():
    for root,name in [(HERE,'INPUTS.sha256'),(PREV,'INPUTS.sha256'),(PREV,'PREDICTIONS.sha256'),
                      (PREV,'SHA256SUMS'),(PREV.parent/'pd03-clock','INPUTS.sha256')]:
        subprocess.run(['sha256sum','--quiet','-c',name],cwd=root,check=True)


def labels(b,i,wait=5,delay=15):
    idx = i[:,None]+np.arange(1+wait//5,13)
    change = b[idx,4]/b[idx[:,0],None,1]-1
    valid = (b[idx,5]>0).all(1)
    reached = abs(change)>=.005-1e-12
    sign = np.where(reached.any(1),np.sign(change[np.arange(len(i)),reached.argmax(1)]),0)
    along = sign[:,None]*change
    onset = (along>=.0025-1e-12).argmax(1)
    first = reached.argmax(1)
    prior = ((along<=-.0025+1e-12)&(np.arange(idx.shape[1])<onset[:,None])).any(1)
    lead = (onset+1+wait//5)*300-delay
    usable = valid&(delay<90)
    target = np.where(usable&(lead>=600),sign,0).astype(int)
    state = np.select([delay>=90,~valid,sign==0,lead<600],['expired','missing','quiet','fast'],'early')
    return pd.DataFrame(dict(i=i,target=target,first_side=sign.astype(int),state=state,
        lead_s=np.where((sign!=0)&usable,lead,np.nan),opposite_first=prior&usable,
        crossing=np.where((sign!=0)&usable,i+first+1+wait//5,-1)))


def generate(b,prior):
    f,ready = matrix(b)
    f = f.drop(columns=['up','down'])
    assert f.shape[1]==15
    X = f.to_numpy()
    rows,models = [],[]
    for d in range(95,365,30):
        lo,hi = (d-90)*D,d*D
        tr = np.flatnonzero(ready[lo:hi-12])+lo
        te = prior[prior.fold==d][['i','decision_ms','original','reverse','split','up_logit','down_logit']].copy()
        ix = te.i.to_numpy()
        assert ready[ix].all() and tr[-1]+12<hi<=ix.min() and ix.max()<(d+30)*D
        old,_ = targets(b[:hi],lo,hi,ready[:hi])
        new = labels(b[:hi],tr)
        for model in ('stripped','forward'):
            train = tr if model=='stripped' else tr[(new.state!='missing').to_numpy()]
            mean,sd = X[train].mean(0),X[train].std(0)
            sd[sd==0]=1
            def z(j):
                return np.column_stack([np.ones(len(j)),np.clip((X[j]-mean)/sd,-5,5)])
            x = z(train)
            for col,(name,s) in enumerate(SIGNS):
                y = old[train-lo,col] if model=='stripped' else (new.loc[new.state!='missing','target']==s).to_numpy(float)
                beta = fit(x,y)
                te[model+'_'+name] = z(ix)@beta
                models.append(dict(fold=d,model=model,side=s,rows=len(train),positive=(y>0).sum(),
                    last_end=train[-1]+12,test_start=hi,intercept=beta[0],
                    **dict(zip(f.columns,beta[1:])),**{'mu_'+k:v for k,v in zip(f.columns,mean)},
                    **{'sd_'+k:v for k,v in zip(f.columns,sd)}))
        for key,a,c in [('raw','up_logit','down_logit'),('stripped','stripped_up','stripped_down'),
                        ('forward','forward_up','forward_down')]:
            te[key] = np.where(te[a]==te[c],te.reverse,np.sign(te[a]-te[c])).astype(int)
        rows.append(te)
    return pd.concat(rows),pd.DataFrame(models)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Enable assertions and choose a new directory')
    check()
    calls = pd.read_csv(PREV/'results/decisions.csv',float_precision='round_trip')
    launch = pd.read_csv(PREV.parent/'pd04-direction/launch/ledger.csv',usecols=['venue','start','i','launch'])
    results,models = [],[]
    for k,start,b in tapes():
        a = calls[(calls.venue==k)&(calls.start==start)]
        pred,m = generate(b,a)
        results.append(pred.assign(venue=k,start=start))
        models.append(m.assign(venue=k,start=start))
    predictions = pd.concat(results).merge(launch,on=['venue','start','i'],validate='1:1')
    assert len(predictions)==len(calls)==1021
    out.mkdir(parents=True)
    predictions.to_csv(out/'calls.csv',index=False)
    pd.concat(models).to_csv(out/'models.csv',index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    main(p.parse_args().out)
