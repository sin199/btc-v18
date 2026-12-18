"""Second implementation: rebuild causal inputs, optimize by BFGS and replay event slots."""
from pathlib import Path
from math import log, fsum
import json
import sys
from scipy.optimize import minimize
from scipy.special import expit
import pandas as pd
import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'w09-diagnosis'))
from grid import market, PERIODS, D, T, F

def cols(name):
    return pd.read_csv(HERE/'results'/name)

def check():
    original=pd.read_csv(HERE.parent/'w09-diagnosis/results/calls.csv.gz')
    models=json.loads((HERE/'results/models.json').read_text())
    short=cols('summary.csv')
    detail=cols('forecasts.csv')
    tests=cols('brier.csv')
    for venue in ('bn','okx'):
        b=market(venue)[0]
        lo,hi=PERIODS['main']
        raw=original[(original.venue==venue)&(original.policy=='Clean')].sort_values('i')
        pred=detail[detail.venue==venue].sort_values('i')
        train=raw[raw.period=='prior']
        assert train.i.max()+12<lo
        np.testing.assert_array_equal(raw[raw.period=='main'].i,pred.i)
        assert pred.i.is_unique and pred.i.max()+12<hi
        def inputs(rows):
            z=[]
            for r in rows.itertuples():
                t=pd.Timestamp(r.utc).value//10**6
                assert t==T+F*(r.i+1) and t==b[r.i,0]+F
                last=b[r.i-288:r.i+1,4]
                diff=[log(v/u) for u,v in zip(last,last[1:])]
                hour=diff[-12:]
                z.append([log(r.score)-log(r.cut),r.side*fsum(hour)/fsum(map(abs,hour)),
                    .5*log(24*fsum(x*x for x in hour)/fsum(x*x for x in diff))])
            return np.array(z)
        learn=inputs(train)
        test=inputs(pred)
        np.testing.assert_allclose(test,pred[['score_log','efficiency','vol_rel']],rtol=0,atol=1e-9)
        x,z=[np.clip((v-learn.mean(0))/learn.std(0),-4,4) for v in (learn,test)]
        y=train.correct.to_numpy().astype(float)
        base=train.groupby('side').correct.agg(['count','sum'])
        offs=np.log((base['sum']+10)/(base['count']-base['sum']+10))
        train_off=train.side.map(offs).to_numpy()
        pred_off=pred.side.map(offs).to_numpy()
        k=pred.i.to_numpy()
        side=pred.side.to_numpy()
        change=side*(b[k+12,4]/b[k+2,1]-1)
        np.testing.assert_array_equal(change>0,pred.correct)
        ratio=b[k+12,4]/b[k+2,1]
        net=change*1e4-2*(1+ratio)-5*(1+ratio+side*(1-ratio)*.0002)
        np.testing.assert_allclose(net,pred.net_bp,atol=1e-7,rtol=0)
        for model,width in [('base',0),('score',1),('state',3)]:
            if width:
                def cost(w):
                    a=x[:,:width]
                    lin=a@w+train_off
                    return (np.sum(np.logaddexp(0.,lin)-y*lin)+10*w@w,
                            a.T@(expit(lin)-y)+20*w)
                fit=minimize(cost,np.zeros(width),method='BFGS',jac=True,options={'gtol':1e-7})
                assert np.max(abs(fit.jac))<1e-5
                np.testing.assert_allclose(fit.x,models[venue]['slopes'][model],atol=1e-7,rtol=0)
                p=expit(z[:,:width]@fit.x+pred_off)
                keep=p>expit(pred_off)
            else:
                p=expit(pred_off)
                keep=np.ones(len(p),bool)
            np.testing.assert_array_equal(keep,pred['keep_'+model])
            np.testing.assert_allclose(p,pred['p_'+model],atol=1e-7,rtol=0)
            row=tests[(tests.model==model)&(tests.venue==venue)].iloc[0]
            assert abs(row.brier-((p-pred.correct)**2).mean())<1e-7
            # Independently enumerate first crossings, then match unused same-direction calls.
            matched={}
            events={1:0,-1:0}
            for s in (1,-1):
                calls=set(k[keep&(side==s)])
                ends=np.flatnonzero(s*(b[12:hi,4]/b[:hi-12,4]-1)>=.01-1e-12)+12
                last=-100
                for e in ends:
                    new=e-last>12
                    last=e
                    if e<lo+12 or not new:continue
                    events[s]+=1
                    for j in range(e-12,e):
                        if s*(b[j,4]/b[e-12,4]-1)>=.0025-1e-12:break
                        if j not in calls or j in matched or e-j<2:continue
                        if s*(b[e,4]/b[j,4]-1)<.0075-1e-12:continue
                        if s*(b[e,4]/b[j+2,1]-1)<.005-1e-12:continue
                        matched[j]=e
                        break
            assert matched=={r.i:int(getattr(r,'event_'+model)) for r in pred.itertuples()
                             if pd.notna(getattr(r,'event_'+model))}
            for r in short[(short.venue==venue)&(short.model==model)].itertuples():
                selected=keep if not r.side else keep&(side==r.side)
                assert selected.sum()==r.sent
                assert r.events==(events[r.side] if r.side else sum(events.values()))
                assert len(set(k[selected])&set(matched))==r.hits
                assert abs(net[selected].mean()-r.net_bp)<1e-7
            print(venue,model,len(pred),int(sum(keep)),len(matched),'verified')

if __name__=='__main__':
    assert __debug__
    check()
