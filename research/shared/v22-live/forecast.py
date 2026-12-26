"""V22-08 rolling probability and conditional-size estimates. No evaluation here."""
import json
from math import ceil
from pathlib import Path
import sys

import numpy as np
from scipy.special import expit

from collect import START, END, F, H
from feed import N, feature_mask, table, emit, sha

FOLD = 28*24
TIMES = np.arange(START+24*H,END,H)
COLS = ("r1 r3 r6 r12 loc1 loc3 loc6 loc12 log_scale log_rms_ratio "
        "log_qty1 log_qty12 efficiency sin cos").split()
ARMS = ("P","S","J")


def design(a):
    x = np.full((len(TIMES),len(COLS)),np.nan)
    scales = np.full(len(TIMES),np.nan)
    for j in np.flatnonzero(feature_mask(a)):
        k = 288+j*12
        day = a[k-288:k]
        valid = day[np.isfinite(day[:,0])]
        last = day[-12:]
        bars = (1e4*np.log(valid[:,3]/valid[:,0]))**2
        short, long = bars[-12:].mean(),bars.mean()
        v = scales[j] = max(1,np.sqrt(3*(short+long)))
        pos,ret = [],[]
        for n in (1,3,6,12):
            w = last[-n:]
            high,low = w[:,1].max(),w[:,2].min()
            c = w[-1,3]
            pos.append((2*c-high-low)/(high-low) if high>low else 0.)
            ret.append(1e4*np.log(c/w[0,0])/v)
        length = abs(last[:,3]-last[:,0]).sum()
        avg = valid[:,5].mean()
        angle = 2*np.pi*(j%24)/24
        x[j] = [*ret,*pos,np.log(v),.5*np.log(max(short,1)/max(long,1)),
                np.log(last[-1,5]/avg),np.log(last[:,5].mean()/avg),
                (last[-1,3]-last[0,0])/length if length else 0.,
                np.sin(angle),np.cos(angle)]
    return x,scales


def standard(x,mu,sd):
    return np.column_stack([np.ones(len(x)),np.clip((x-mu)/sd,-5,5)])


def estimate(x,g,v):
    mu,sd = x.mean(0),x.std(0)
    sd[sd==0] = 1.
    z = standard(x,mu,sd)
    penalty = np.diag(np.r_[0.,np.full(z.shape[1]-1,.1)])
    up = (1+np.sign(g))*.5
    assert 0 < up.mean() < 1
    beta = np.zeros(z.shape[1])
    for _ in range(60):
        p = expit(z@beta)
        grad = z.T@(p-up)/len(p)+penalty@beta
        if max(abs(grad)) < 1e-11:
            break
        hessian = (z.T*(p*(1-p)))@z/len(p)+penalty
        beta -= np.linalg.solve(hessian,grad)
    else:
        raise ArithmeticError("probability fit did not converge")

    def magnitude(weights):
        w = weights/weights.sum()
        return np.linalg.solve((z.T*w)@z+penalty,z.T@(w*abs(g)/v))
    return mu,sd,np.asarray([beta,magnitude(up),magnitude(1-up)])


def forecast(x,v,params):
    mu,sd,coef = params
    logits = standard(x,mu,sd)@coef.T
    p = expit(logits[:,0])
    u,d = np.maximum(0,logits[:,1:].T)*v
    sign = np.where(p>=.5,1,-1)
    edge = p*u-(1-p)*d
    confidence = abs(2*p-1)
    symmetric = confidence*(u+d)/2
    joint = sign*edge
    return np.column_stack([p,u,d,sign,confidence,symmetric,joint,7*(2+edge/1e4)])


def fit_fold(a,x,scale,fold):
    start = (4+fold)*FOLD
    split = start-FOLD
    js = np.arange(start-4*FOLD,split)
    # Label access is confined to the training indices, never calibration or test.
    entry = 288+12*js+1
    end = entry+5
    assert START+(end[-1]+1)*F<TIMES[split]
    g = (a[end,3]-a[entry,0])*10000/a[entry,0]
    train = np.isfinite(g+scale[js])
    cal = np.arange(split,start)
    cal = cal[np.isfinite(scale[cal])]
    meta = dict(fold=fold,train_start=int(TIMES[js[0]]),cal_start=int(TIMES[split]),
                start=int(TIMES[start]),fit_n=int(train.sum()),cal_n=len(cal))
    if train.sum()<ceil(.9*len(js)) or len(cal)<ceil(.9*FOLD):
        return meta,None
    chosen = js[train]
    params = estimate(x[chosen],g[train],scale[chosen])
    thresholds = np.quantile(forecast(x[cal],scale[cal],params)[:,4:7],.75,axis=0)
    meta.update(last_label=int(START+(end[train][-1]+1)*F),
                mu=params[0].tolist(),sd=params[1].tolist(),coef=params[2].tolist(),
                cutoff=thresholds.tolist())
    return meta,params


def decide(scores,thresholds):
    """The first observed qualifying score consumes its arm's one opportunity."""
    selected = [-1,-1,-1]
    for hour,row in enumerate(scores):
        for j,s in enumerate(row):
            if selected[j]<0 and np.isfinite(s) and (s>=thresholds[j] or hour==3):
                selected[j]=hour
    return selected


def main(inputs,dest):
    assert __debug__
    path = inputs/"bars.npy"
    assert json.loads((inputs/"quality.json").read_text())["bars"]==sha(path)
    a = np.load(path,allow_pickle=False)
    assert a.shape==(N,7)
    x,v = design(a)
    dest.mkdir()
    models,clocks,actions = [],[],[]
    for fold in range(12):
        meta,params = fit_fold(a,x,v,fold)
        models.append(meta)
        start = (4+fold)*FOLD
        part = np.arange(start,start+FOLD)
        pred = np.full((FOLD,8),np.nan)
        thresholds = meta.get("cutoff",[np.inf]*3)
        if params is not None:
            ok = np.isfinite(v[part])
            pred[ok] = forecast(x[part[ok]],v[part[ok]],params)
        for j,i in enumerate(part):
            vals = (v[i],*x[i],*pred[j])
            clocks.append((TIMES[i],fold,*(float(z) if np.isfinite(z) else None for z in vals)))
        for j in range(0,FOLD,4):
            selected = decide(pred[j:j+4,4:7],thresholds)
            out = [TIMES[start+j],fold]
            for k,hour in enumerate(selected):
                if hour<0:
                    out.extend([None]*3)
                else:
                    q = pred[j+hour]
                    out.extend([TIMES[start+j+hour],int(q[3]),int(q[4+k]<thresholds[k])])
            idx = selected[2]
            out.append(int(pred[j+idx,6]>pred[j+idx,7]) if idx>=0 else None)
            actions.append(out)
    emit(dest/"models.json",models)
    table(dest/"predictions.csv.gz","T fold v "+" ".join(COLS)+" p U D side P S J cost",clocks)
    table(dest/"choices.csv","block fold P P_s P_forced S S_s S_forced J J_s J_forced plus",actions)
    emit(dest/"manifest.json",{name:sha(dest/name)
                              for name in ("choices.csv","predictions.csv.gz","models.json")})
    print("sealed",len(models),"folds,",len(clocks),"opportunities,",len(actions),"blocks")


if __name__=="__main__":
    main(*map(Path,sys.argv[1:]))
