"""Targets only. Each segment is passed separately, with its own right boundary."""
import numpy as np
from core import H, SIDES, EPS, stop_price


def outcomes(b):
    n = len(b)-H
    op,hi,lo,cl = (b[k].to_numpy() for k in ['open','high','low','close'])
    c = cl[:n]
    first = np.zeros(n,int)
    step = np.zeros(n,int)
    for j in range(1,H+1):
        diff = cl[j:j+n]-c
        hit = (step==0)&(np.abs(diff)>=c*.0035-EPS)
        first[hit] = np.sign(diff[hit]).astype(int)
        step[hit] = j
    direction = np.where(step>=3,first,0)
    y = dict(first=first,step=step,direction=direction)
    entry = op[2:n+2]
    for s in SIDES:
        stop = stop_price(b,s).to_numpy()[:n]
        bad,good = (lo,hi) if s==1 else (hi,lo)
        invalid = s*(bad[1:n+1]-stop)<=EPS
        chase = np.abs(entry-c)>c*.0015+EPS
        gap = s*(entry-stop)<=EPS
        valid = np.isfinite(stop)&~(invalid|chase|gap)
        why = np.select([invalid,gap,chase,valid],['wait_stop','open_stop','deviation','filled'],'warmup')
        target = entry*(1+s*.0045)
        active = valid.copy()
        reason = np.where(valid,'expiry','none').astype(object)
        price = np.where(valid,cl[H:H+n],np.nan)
        offset = np.where(valid,H,0)
        for j in range(2,H+1):
            o = op[j:j+n]
            for mask,name,px,when in [
                (s*(o-stop)<=EPS,'open_stop',o,j-1),
                (s*(o-target)>=-EPS,'open_target',o,j-1),
                (s*(bad[j:j+n]-stop)<=EPS,'stop',stop,j),
                (s*(good[j:j+n]-target)>=-EPS,'target',target,j)]:
                take = mask&active
                price[take],reason[take],offset[take] = px[take],name,when
                active[take] = False
        win = np.isin(reason,['open_target','target'])
        y[s] = dict(valid=valid,why=why,stop=stop,win=win,exit=price,
                    reason=reason,offset=offset)
    return y
