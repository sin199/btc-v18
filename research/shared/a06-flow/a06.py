"""Fixed A06 sampling, features and strictly purged forecasts."""
from pathlib import Path
import os
import sys
import subprocess

for name in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
    os.environ[name] = "1"
HOME = Path(__file__).resolve().parent
W05 = HOME.parent/"w05-absorption"
sys.path.insert(0,str(W05))
from market import market, prior, check, np, pd, D, F, N, T, END
from extend import complete
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.preprocessing import StandardScaler

WINDOWS = dict(earlier=(95*D,275*D),main=(275*D,N),extra=(N,END))
MODELS = ("Price","Flow","Lag")
CATEGORIES = ("continue","reverse","neither")


def checks():
    if not __debug__:
        raise RuntimeError("Use Python without -O")
    check()
    for folder, filename in ((W05,"EXTENDED.sha256"), (HOME,"INPUTS.sha256")):
        subprocess.run(["sha256sum","--quiet","-c",filename],cwd=folder,check=True)


def source(venue):
    b, tape, _, _ = market(venue)
    if venue == "okx":
        complete(W05/"history",b,tape)
    _, v, buy = tape
    assert len(b)==END and np.array_equal(b[:,0],T+F*np.arange(END))
    valid = np.isfinite(v).all(1) & np.isfinite(buy).all(1)
    assert ((buy[valid]>=0)&(buy[valid]<=v[valid])&(v[valid]>0)).all()
    return b,v,buy


def starts(close):
    """Cross 25 bp in 15 minutes with a same-side last bar. Never inspect the endpoint."""
    r = np.r_[np.full(3,np.nan),1e4*(close[3:]/close[:-3]-1)]
    d = np.sign(r)
    eligible = ((abs(r)>=25-1e-8) & (d*np.r_[np.nan,r[:-1]]<25-1e-8) &
                (d*np.r_[np.nan,np.diff(close)]>0))
    chosen = []
    for i in np.flatnonzero(eligible):
        if not chosen or i-chosen[-1]>12:
            chosen.append(i)
    idx = np.asarray(chosen,int)
    return idx,d[idx].astype(int)


def inputs(b,v,buy,i,d):
    """Inputs are available by close i+1. i+2 and later are forbidden."""
    assert i.min()>=288 and i.max()+1<len(b)
    c = b[:,4]
    volume = b[:,5]
    ret = np.r_[np.nan, np.diff(np.log(c))*1e4]
    rms = np.sqrt(pd.Series(ret*ret).rolling(D).mean().to_numpy()[i])
    assert np.all(rms>0)
    p = {}
    for w in (1,3,12,48):
        p["move"+str(w)] = d*np.log(c[i]/c[i-w])*1e4/rms/np.sqrt(w)
    p["step"] = d*ret[i+1]/rms
    hour = i[:,None]-np.arange(12)
    p["efficiency"] = d*ret[hour].sum(1)/np.maximum(1e-9,abs(ret[hour]).sum(1))
    p["log_vol"] = np.log(rms)
    p["vol_ratio"] = np.sqrt((ret[hour]**2).mean(1))/rms
    for name,j in (("start",i),("next",i+1)):
        p[name+"_location"] = d*(2*c[j]-b[j,2]-b[j,3])/np.maximum(b[j,2]-b[j,3],1e-10)
        p[name+"_qty"] = np.log(np.maximum(volume[j],1e-10) /
                                 np.maximum(volume[j[:,None]-np.arange(1,13)].mean(1),1e-10))
    delta = 2*buy-v
    def flow(k):
        out = {}
        for w in (1,3,12):
            idx = k[:,None]-np.arange(w)
            dv = delta[idx]
            out["net"+str(w)] = d*dv.sum((1,2))/v[idx].sum((1,2))
            out["share"+str(w)] = (d[:,None,None]*dv>0).mean((1,2))
        for label,j in (("last",k),("response",k+1)):
            out["late_"+label] = d*(delta[j,3:].sum(1)/v[j,3:].sum(1) -
                                     delta[j,:3].sum(1)/v[j,:3].sum(1))
        out["check"] = d*delta[k+1].sum(1)/v[k+1].sum(1)
        out["change"] = out["check"]-out["net1"]
        return pd.DataFrame(out)
    price = pd.DataFrame(p)
    fresh, old = flow(i), flow(i-1)
    groups = dict(Price=price,Flow=pd.concat([price,fresh],axis=1),Lag=pd.concat([price,old],axis=1))
    ready = np.logical_and.reduce([np.isfinite(x.to_numpy()).all(1) for x in groups.values()])
    return groups,ready,rms*np.sqrt(10)


def outcomes(b,i,d):
    """Close crossings, not candle wicks. Caller supplies only matured indices."""
    assert i.max()+12<len(b)
    entry = b[i+3,1]
    move = d[:,None]*(b[i[:,None]+np.arange(3,13),4]/entry[:,None]-1)*1e4
    passed = abs(move)>=50-1e-8
    hit = passed.any(1)
    first = passed.argmax(1)
    kind = np.where(hit,(move[np.arange(len(i)),first]<0).astype(int),2)
    targets = np.column_stack([np.maximum(move.max(1),0),np.maximum(-move.min(1),0),move[:,-1]])
    return kind,targets,np.where(hit,(first+1)*5,np.nan)


def model(x, fit, test, y, z, scale):
    x = x.to_numpy()
    norm = StandardScaler().fit(x[fit])
    tr = norm.transform(x[fit]).clip(-5,5)
    te = norm.transform(x[test]).clip(-5,5)
    lr = LogisticRegression(C=.1, max_iter=1500, tol=1e-9).fit(tr,y)
    assert np.array_equal(lr.classes_, [0,1,2]) and lr.n_iter_.max()<1500
    reg = Ridge(alpha=100).fit(tr,z)
    estimate = reg.predict(te)
    estimate[:,:2] = np.maximum(estimate[:,:2],0)
    return lr.predict_proba(te), estimate*scale[test,None]


def forecasts(k,b,v,buy):
    j,s = starts(b[:,4])
    keep = (j>=D) & (j+1<len(b))
    i,d = j[keep],s[keep]
    x,ready,scale = inputs(b,v,buy,i,d)
    rows,folds = [],[]
    for phase,(left,right) in WINDOWS.items():
        for begin in range(left,right,30*D):
            train = np.flatnonzero(ready & (i>=begin-90*D) & (i+12<begin))
            pick = np.flatnonzero((i>=begin)&(i<min(begin+30*D,right-12)))
            if len(pick)==0:
                continue
            t = pick[ready[pick]]
            assert i[train].max()+12 < begin <= i[pick].min()
            y,values,_ = outcomes(b[:begin],i[train],d[train])
            z = (values/scale[train,None]).clip(-5,5)
            fitted = len(train)>=100 and len(np.unique(y))==3
            folds.append(dict(venue=k,phase=phase,seg=begin//D,fit=len(train),
                last_label=i[train].max()+12,first_test=i[pick].min(),n=len(pick),ready=len(t),
                fitted=fitted,**{c:int((y==u).sum()) for u,c in enumerate(CATEGORIES)}))
            frame = pd.DataFrame(dict(venue=k,phase=phase,seg=begin//D,i=i[pick],d=d[pick],
                ready=ready[pick],fitted=fitted,scale=scale[pick]),index=pick)
            frame["net15"] = x["Flow"].net3.to_numpy()[pick]
            frame["net5"] = x["Flow"].check.to_numpy()[pick]
            for a,c in enumerate(CATEGORIES):
                frame["Prior_"+c] = (y==a).mean()
            for a,c in enumerate(("forward","adverse")):
                frame["Median_"+c] = np.median(z[:,a])*scale[pick]
            if fitted and len(t):
                for name in MODELS:
                    prob, pred = model(x[name],train,t,y,z,scale)
                    for a,c in enumerate(CATEGORIES):
                        frame.loc[t,name+"_"+c] = prob[:,a]
                    for a,c in enumerate(("forward","adverse","signed")):
                        frame.loc[t,name+"_"+c] = pred[:,a]
            rows.append(frame)
    return pd.concat(rows,ignore_index=True),folds
