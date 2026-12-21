"""Two conditional risks with the prior direction fixed. Never load funding here."""
from source import HERE, D,H,STEP,Path,verify,np,pd,tape,sys,json
from model import TRAIN,CAL,SIDES,select,fit_head,clocks,rate,inputs,save
from model_basis import targets,PRICE
from label import persistent
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from scipy.special import expit

GATES=('previous','slow','active','chain')
STOP=635*D-H


def calendar(b,x,valid):
    a=clocks(b,x)
    ready=x.notna().all(axis=1).values
    ix=np.arange(TRAIN-H)
    fit=ix[ready[ix]&valid[ix]]
    cal=np.flatnonzero(ready[TRAIN:CAL-H])+TRAIN
    assert fit[-1]+H<cal[0] and cal[-1]+H<CAL
    aim=targets(b.iloc[:TRAIN])[fit]
    m=dict(features=list(a),name='A1',heads={})
    for s in SIDES:
        m['heads'][str(s)]=fit_head('boost',a.values[fit],(aim==s).astype(int),a.values[cal])
    m['cuts']=np.quantile(rate(m,a.iloc[cal]),.98,axis=0).tolist()
    hist=[]
    for lo,hi in [(TRAIN,CAL),(CAL,STOP)]:
        j=np.arange(lo,hi)
        ok=ready[j]
        prob=np.zeros((len(j),2))
        prob[ok]=rate(m,a.iloc[j[ok]])
        signal,_=select(prob,m['cuts'],b.t.values[j])
        hist.append(pd.DataFrame(dict(j=j,t=b.t.values[j],a1=signal))[signal!=0])
    return m,pd.concat(hist,ignore_index=True)


def score(m,x,tie):
    z=np.clip((x-m['mean'])/m['scale'],-5,5)
    p=expit(z@np.array(m['coef']).T+m['bias'])
    norm=p[:,:3]/p[:,:3].sum(1)[:,None]
    side=np.where(p[:,0]==p[:,1],tie,np.sign(p[:,0]-p[:,1])).astype(int)
    up,dn,rest=norm.T
    e,q=p[:,3:].T
    scores=np.column_stack((np.maximum(up,dn),1-e,1-q,(1-e)*(1-q)))
    assert np.isfinite(scores).all() and (abs(side)==1).all()
    return side,scores,np.column_stack((norm,e,q))


def fit(ticks,x,valid,start,cal):
    split=start-60*D
    j=np.arange(split-TRAIN,split-H)
    j=j[valid[j]&np.isfinite(x[j]).all(axis=1)]
    assert len(cal)>=20 and j[-1]+H<split<=cal.j.min() and cal.j.max()+H<start
    both,orig,_=persistent(ticks[:split*5],j)
    early=(orig[1]>=0)&(orig[1]<11)
    quiet=(orig[1]<0)|(orig[3]==0)
    scale=StandardScaler().fit(x[j])
    z=np.clip(scale.transform(x[j]),-5,5)
    m=dict(start=start,first=int(j[0]),last=int(j[-1]),fields=PRICE,mean=scale.mean_.tolist(),
           scale=scale.scale_.tolist(),coef=[],bias=[],counts=[],n=len(j),survivors=int(sum(~early)))
    for l,aim in enumerate([both==1,both==-1,both==0,early,quiet]):
        mask=~early if l==4 else slice(None)
        model=LogisticRegression(C=.005,max_iter=1000,tol=1e-9).fit(z[mask],aim[mask])
        assert model.n_iter_.max()<1000
        m['coef'].append(model.coef_[0].tolist())
        m['bias'].append(float(model.intercept_[0]))
        m['counts'].append(int(aim[mask].sum()))
    sides,ranks,_=score(m,x[cal.j],cal.a1.values)
    m.update(cuts=[],cal_count=[])
    for s in SIDES:
        a=ranks[sides==s]
        m['cal_count'].append(len(a))
        m['cuts'].append(np.quantile(a if len(a)>=20 else ranks,.3,axis=0).tolist())
    return m


def predict(m,x,g):
    h=g.copy()
    side,r,p=score(m,x[g.j],g.a1.values)
    h['all']=side
    h[['up','down','other','early_risk','quiet_risk']]=p
    h['block']=m['start']//D
    for i,key in enumerate(GATES):
        cut=np.array(m['cuts'])[(side==-1).astype(int),i]
        h[key+'_score']=r[:,i]
        h[key+'_cut']=cut
        h[key]=np.where(r[:,i]>=cut,side,0)
    return h


def run(out):
    verify('INPUTS','DATA')
    out.mkdir(parents=True,exist_ok=False)
    (out/'weights').mkdir()
    calls,history=[],[]
    for k in ('bn','okx'):
        for y in (2022,2023):
            b,ticks,valid=tape(k,y)
            z=inputs(b)
            a,h=calendar(b,z,valid)
            h['venue'],h['year']=k,y
            h['hour']=np.where(z.ret12.values[h.j]==0,h.a1,np.sign(z.ret12.values[h.j])).astype(int)
            h['long'],h['short']=1,-1
            history.append(h)
            head=out/'weights'/f'{k}-{y}'
            save(head.with_suffix('.json'),a)
            x=z[PRICE].to_numpy()
            print(k,y,len(h),flush=True)
            for day in range(275,635,30):
                start=day*D
                cal=h[(h.j>=start-60*D)&(h.j+H<start)]
                test=h[(h.j>=start)&(h.j<start+30*D)]
                print(day,len(cal),len(test),end=' / ',flush=True)
                m=fit(ticks,x,valid,start,cal)
                save(head.parent/f'{head.name}-{day}.json',m)
                calls.append(predict(m,x,test))
            print()
    forecast=pd.concat(calls,ignore_index=True)
    assert not forecast.duplicated(['venue','t']).any()
    pd.concat(history,ignore_index=True).to_csv(out/'calendar.csv',index=False)
    forecast.to_csv(out/'calls.csv',index=False)
    print(forecast.groupby(['venue','year']).chain.agg(['size',lambda g:(g!=0).sum()]))


if __name__=='__main__':
    run(Path(sys.argv[1]))
