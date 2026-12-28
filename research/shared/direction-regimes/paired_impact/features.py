"""Predictors as of T+60 or T+90. The only tick input passed here has at most 80 seconds."""
import numpy as np
import pandas as pd
from .base import check

PRICES = ["r1","r15","r60","perp_now","spot_now"]
BASIC = PRICES+["perp_flow","spot_flow"]
IMPACT = [venue+"_"+name for venue in ("perp","spot") for name in ("follow","unwind","absorb")]
FULL = BASIC+IMPACT
MODELS = {"P":PRICES,"A":BASIC,"X":FULL,"J":FULL,"D":IMPACT,"E":FULL}
SIMPLE = ["long","short","move15","fade15","perp","fade_perp","spot","fade_spot"]


def clip(x):
    return np.clip(x,0,1)


def responses(r,u):
    # Reduce each observed pair in the chosen temporal order, without bridging the ends.
    out = []
    for a,b in [(0,1),(1,0)]:
        amount = u[:,:-1,a]
        d = np.sign(amount)
        lead = clip(d*(r[:,:-1,a]-r[:,:-1,b]))
        own = clip(d*r[:,:-1,a])
        back = clip(-d*r[:,1:,a])
        out += [(amount*lead*clip(d*r[:,1:,b])).sum(1),
                (amount*lead*back).sum(1),(amount*(1-own)*back).sum(1)]
    return np.stack(out,axis=1)


def observe(records,history):
    n,h,venues,fields = records.shape
    check(h in (50,80) and venues==2 and fields==7 and n==len(history),"window dimensions")
    valid = (records[:,:,:,6]>=0).all(axis=(1,2)) & history.minute_ok.to_numpy()
    traded = records[:,:,:,6]>0
    valid &= traded[:,:5].any(1).all(1) & traded[:,-5:].any(1).all(1)
    ids = np.flatnonzero(valid)
    data = records[ids]
    live = traded[ids]
    ii = np.arange(len(ids))[:,None]
    cols = np.arange(2)
    first = data[ii,live.argmax(1),cols,0]
    latest = np.maximum.accumulate(np.where(live,np.arange(h)[None,:,None],-1),axis=1)
    index = latest[:,4::5,:]
    check((index>=0).all(),"initial segment has no print")
    end = data[ii[:,:,None],index,cols,3]
    prev = np.concatenate((first[:,None,:],end[:,:-1,:]),axis=1)
    r = np.clip((end-prev)*10000/(prev*3),-1.,1.)
    vol,buy = (data[:,:,:,k].reshape(len(ids),h//5,5,2).sum(2) for k in (4,5))
    totals = vol.sum(1)
    check((totals>0).all() and (buy>=0).all() and (buy<=vol).all(),"active amount")
    net = 2*buy-vol
    u = net/totals[:,None,:]
    flow = net.sum(1)/totals
    current = (end[:,-1]-first)*10000/first
    history_prices = history[["before1","before15","before60"]].to_numpy()[ids]
    moves = (history.close.to_numpy()[ids,None]-history_prices)*10000/history_prices
    common = np.c_[moves,current,flow]
    order = np.r_[np.arange(0,h//5,2),np.arange(1,h//5,2)]
    values = np.full((n,len(FULL)),np.nan)
    values[ids] = np.c_[common,responses(r,u)]
    placebo = values.copy()
    placebo[ids,len(BASIC):] = responses(r[:,order],u[:,order])
    check(np.isfinite(values[valid]).all() and np.isfinite(placebo[valid]).all(),"design")
    return valid,pd.DataFrame(values,columns=FULL),pd.DataFrame(placebo,columns=FULL)


def build(data,history):
    ok,x,fake = observe(data,history)
    ok50,early,_ = observe(data[:,:50],history)
    matrices = {}
    for key,columns in MODELS.items():
        source = early if key=="E" else fake if key=="J" else x
        matrices[key] = source[columns].to_numpy()
    side = np.sign(history.close.to_numpy()-history.before15.to_numpy())
    side = np.where(history.minute_ok,side,0)
    constant = np.ones(len(side),dtype=int)
    p,s = np.sign(x[["perp_flow","spot_flow"]].fillna(0).to_numpy()).T
    simple = pd.DataFrame(np.column_stack([constant,-constant,side,-side,p,-p,s,-s]).astype(int),
                          columns=SIMPLE)
    return matrices,ok,ok50,simple
