"""Two fixed targets for the stated holding period. Equal-weight mirrored samples."""
from sklearn.linear_model import LogisticRegression
from market import np,pd,END,D,CUT,START,N
from first import inputs


def forecasts(k,b,m,q):
    x,names=inputs(b,m,q)['flow']
    ok=np.isfinite(x).all(1)
    ix=np.arange(END)
    base=5*(ix+1)+1
    records=[]
    scores={}
    for h in [30,60]:
        y=np.sign(m[base+h-1,3]-m[base,0]).astype(int)
        prob=np.full(END,np.nan)
        for day in range(95,367,30):
            start=day*D
            stop=min(END,start+30*D)
            tr=np.arange((day-90)*D,start-13)
            tr=tr[ok[tr]&(y[tr]!=0)]
            te=np.arange(start,stop)
            te=te[ok[te]]
            assert (tr[-1]+1)*5+1+h<start*5
            rms=np.maximum(1e-10,np.sqrt(np.mean(x[tr]**2,axis=0)))
            scale=lambda idx: np.clip(x[idx]/rms,-5,5)
            a=scale(tr)
            fit=LogisticRegression(C=.001,fit_intercept=False,tol=1e-9,max_iter=500,random_state=2203)
            fit.fit(np.vstack([a,-a]),np.r_[y[tr],-y[tr]],sample_weight=np.full(2*len(tr),.5))
            assert fit.n_iter_[0]<500
            prob[te]=fit.predict_proba(scale(te))[:,1]
            records.extend(dict(venue=k,h=h,day=day,start=start,stop=stop,n=len(tr),last=int(tr[-1]),
                                tested=len(te),feature=nm,rms=r,weight=w)
                           for nm,r,w in zip(names,rms,fit.coef_[0],strict=True))
        scores[h]=prob
    choice=np.select([(scores[30]>=.55)&(scores[60]>=.55),(scores[30]<=.45)&(scores[60]<=.45)],[1,-1],0)
    return choice,scores,records
