import numpy as np
from sklearn.linear_model import LogisticRegression,Ridge
from .labels import brier
DAY=86400000; F=300000
def boundaries(t,begin,valid,lab):
    # t denotes decision/close. Assign fold by *opening* day, as R15.
    open_=t-F; a=begin-90*DAY; b=begin-30*DAY
    good=valid&np.isfinite(lab['r'])
    # Labels mature strictly before the next partition's opening timestamp.
    tr=np.flatnonzero(good&(open_>=a)&(open_<b)&(t+12*F<b))
    ca=np.flatnonzero(good&(open_>=b)&(open_<begin)&(t+12*F<begin))
    if len(tr)<1000 or len(ca)<300: raise ValueError('INSUFFICIENT_TRAIN_CAL')
    return tr,ca
def scaler(a):
    return np.mean(a,axis=0),np.maximum(np.std(a,axis=0),1e-10)
def transform(a,s):return np.clip((a-s[0])/s[1],-5,5)
def sigmoid(x,y,C=.01,intercept=True):
    if not(np.isfinite(x).all() and np.isfinite(y).all()):raise ValueError('INVALID_FIT')
    t=y==.5; ys=np.where(y==.5,1,y).astype(int); w=np.where(t,.5,1.)
    if len(np.unique(np.r_[ys,np.zeros(t.sum())]))<2: return float(y.mean())
    m=LogisticRegression(C=C,fit_intercept=intercept,solver='lbfgs',max_iter=500,tol=1e-9,random_state=1816)
    m.fit(np.vstack([x,x[t]]),np.r_[ys,np.zeros(t.sum(),int)],sample_weight=np.r_[w,np.full(t.sum(),.5)])
    if m.n_iter_[0]>=500: raise ValueError('FIT_NONCONVERGENCE')
    return m
def prob(m,x):return np.full(len(x),m) if isinstance(m,float) else m.predict_proba(x)[:,1]
def candidates(t,sigma,cut,last=-10**18):
    ans=np.zeros(len(t),bool)
    for i in np.flatnonzero(sigma>=cut):
        if t[i]-last>6*F: ans[i]=True; last=t[i]
    return ans
def design(f,ix,sc):
    z=transform(f['z'][ix],sc['z']); g=transform(f['g'][ix],sc['g'])
    cross=(z[:,:,None]*g[:,None,:]).reshape(len(ix),-1)
    return np.column_stack([z,g,transform(cross,sc['cross'])])
def refs(f,ix,m):
    h=f['z'][ix,m['hour_ix']:m['hour_ix']+1]
    q=np.clip(f['z'][ix]/m['mirror_rms'],-5,5)
    return np.column_stack([np.full(len(ix),.5),np.full(len(ix),m['prior']),prob(m['momentum'],transform(h,m['momentum_scale'])),prob(m['mirror'],q)])
def predict(f,ix,m):
    d=design(f,ix,m['sc']); v0=transform(f['g'][ix,:1],m['v0s'])
    v1=transform(np.column_stack([f['g'][ix,:1],f['u'][ix]]),m['v1s'])
    rr=refs(f,ix,m)
    return dict(pv0=prob(m['v0'],v0),pv1=prob(m['v1'],v1),pd1=prob(m['d1'],d),pdref=rr[:,m['ref_ix']],m=m['e'].predict(d),ref_all=rr)
def fit(f,lab,begin,b=None):
    tr,ca=boundaries(f['t'],begin,f['valid'],lab)
    s={'z':scaler(f['z'][tr]),'g':scaler(f['g'][tr])}
    z=transform(f['z'][tr],s['z']); g=transform(f['g'][tr],s['g'])
    s['cross']=scaler((z[:,:,None]*g[:,None,:]).reshape(len(tr),-1))
    mat=design(f,tr,s); y=lab['d'][tr]
    v0=f['g'][tr,:1]; v1=np.column_stack([v0,f['u'][tr]]); v0s=scaler(v0); v1s=scaler(v1)
    hi=f['zn'].index('r12'); hx=f['z'][tr,hi:hi+1]; hs=scaler(hx)
    rms=np.maximum(np.sqrt(np.mean(f['z'][tr]**2,0)),1e-10)
    mir=np.clip(f['z'][tr]/rms,-5,5)
    # mirror sample total weight one per original observation; C matches R15.
    # Equal duplication would double effective C, therefore use explicit original weights.
    yy=np.r_[y,1-y]; xx=np.vstack([mir,-mir]); tie=yy==.5
    mm=LogisticRegression(C=.001,fit_intercept=False,solver='lbfgs',max_iter=500,tol=1e-9,random_state=1815)
    mm.fit(np.vstack([xx,xx[tie]]),np.r_[np.where(tie,1,yy).astype(int),np.zeros(tie.sum(),int)],sample_weight=np.r_[np.where(tie,.25,.5),np.full(tie.sum(),.25)])
    if mm.n_iter_[0]>=500:raise ValueError('MIRROR_NONCONVERGENCE')
    m=dict(sc=s, v0s=v0s,v1s=v1s,v0=sigmoid(transform(v0,v0s),lab['v'][tr]),v1=sigmoid(transform(v1,v1s),lab['v'][tr]),
           d1=sigmoid(mat,y),e=Ridge(alpha=100,fit_intercept=True).fit(mat,lab['r'][tr]),prior=float(y.mean()),hour_ix=hi,
           momentum_scale=hs,momentum=sigmoid(transform(hx,hs),y),mirror=mm,mirror_rms=rms,ref_ix=0,cut=float(np.quantile(f['sigma'][ca],.98)),
           begin=int(begin),train_count=len(tr),cal_count=len(ca),train_end=int(f['t'][tr[-1]]+12*F),cal_end=int(f['t'][ca[-1]]+12*F),
           zn=f['zn'],un=f['un'],gn=f['gn'])
    sel=candidates(f['t'][ca],f['sigma'][ca],m['cut']); idx=ca[sel] if sel.sum()>=20 else ca
    ps=refs(f,idx,m); m['ref_ix']=int(np.argmin(brier(ps,lab['d'][idx,None]).mean(0))); m['ref_cal_count']=len(idx)
    pc=predict(f,ca,m); m['v0cut']=float(np.quantile(pc['pv0'],.98)); m['v1cut']=float(np.quantile(pc['pv1'],.98))
    if b is not None:
        from .paths import train_bank
        m.update(train_bank(b,f,tr,ca,begin,pc['ref_all'][:,3]))
    return m
def action(p,m):
    return 1 if p>=.55 and m>20 else -1 if p<=.45 and m< -20 else 0
