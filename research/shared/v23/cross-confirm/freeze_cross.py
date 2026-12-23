"""Build peer confirmation from data already closed at each original reminder."""
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
PREC=HERE.parent/'precision'
LABELS=HERE.parent/'labels-test'
PAY=HERE.parent/'payoff'
for path in (PREC,PAY):
    sys.path.insert(0,str(path))
from freeze_payoff import D,STEP,MINUTE,market
from clocks_wave import clocks,weights,tree,rate,PRICE,direction,inputs
from core import probability
from precision_inputs import KEY,all_inputs
from freeze_extension import markets
from lock_precision import wilson
from precision_inputs import read

DAY=86400000
HOUR=3600000
GZIP=dict(method='gzip',mtime=0)
PEER={'okx':'bn','bn':'okx'}


def pin(*names):
    from lock_precision import pin as previous
    previous('ACTIONS','RESULTS','PRESERVE_RESULTS','AUDIT')
    for n in ('INPUTS',*names):
        subprocess.run(['sha256sum','--quiet','-c',n+'.sha256'],cwd=HERE,check=True)


def aligned(f,b,x,venue,year,stale):
    stamp=f.t.values-stale*STEP
    i=np.searchsorted(b.t.values,stamp)
    present=(i<len(b))
    contains=b.t.values[np.minimum(i,len(b)-1)]==stamp
    good=present&contains&(i>=275*D)
    out=pd.DataFrame(dict(t=f.t.values,peer_t=np.where(good,stamp,0),
                          peer_j=np.where(good,i,-1),peer_dual=0,peer_expiry=0))
    if not good.any():
        return out
    shadow=np.flatnonzero(good)
    a=clocks(b,x)
    ready=np.isfinite(a.values[i[shadow]]).all(1)
    use=shadow[ready]
    if not len(use):
        return out
    block=275+30*((i[use]//D-275)//30)
    if year==2026:
        block=block.clip(max=335)
    old=tree(venue,year)
    for day in np.unique(block):
        index=use[block==day]
        j=i[index]
        raw=rate(old,a.iloc[j])/old['cuts']
        v=np.sign(raw[:,0]-raw[:,1]).astype(int)
        hour=np.sign(x.ret12.values[j]).astype(int)
        backup=np.where(v,v,np.where(hour,hour,1))
        _, scores=direction(weights(venue,year,int(day)),x[PRICE].values[j],backup)
        dual=np.sign(scores[:,0]-scores[:,1]).astype(int)
        model=json.loads((LABELS/'predictions/models'/f'{venue}-{year}-{day}-expiry.json').read_text())
        assert model['features']==list(a)
        h=np.column_stack([probability(model['heads'][str(s)],a.values[j])[:,1] for s in (1,-1)])
        out.loc[index,'peer_dual']=dual
        out.loc[index,'peer_expiry']=np.sign(h[:,0]-h[:,1]).astype(int)
    return out


def evidence(f):
    rows=[]
    for k in ('bn','okx'):
        peer=PEER[k]
        for (year,sample),group in f[f.venue==k].groupby(['year','sample'],sort=False):
            g=group[KEY+['sample','dual','expiry']].copy().reset_index(drop=True)
            if sample=='archive7':
                b,_=markets(peer)
                x=inputs(b)
            else:
                b,_,_,x=market(peer,int(year))
            for lag in (0,1):
                a=aligned(g,b,x,peer,int(year),lag)
                g=g.merge(a.rename(columns={name:f'{name}{lag}' for name in a if name!='t'}),
                          on='t',validate='1:1')
            earlier=f[(f.venue==peer)&(f.year==year)&(f['sample']==sample)].sort_values('t')
            near=pd.merge_asof(g.sort_values('t'),earlier[['t','dual']].rename(
                     columns={'t':'alert_t','dual':'alert_side'}),left_on='t',right_on='alert_t',
                     tolerance=10*MINUTE,direction='backward')
            near['local']=np.sign(near.expiry).eq(near.dual)
            near['peer_vote']=near.peer_dual0.eq(near.dual)
            near['peer_alert']=near.alert_side.eq(near.dual)
            near['consensus']=near.local&near.peer_vote&near.peer_expiry0.eq(near.dual)
            near['stale']=near.local&near.peer_dual1.eq(near.dual)&near.peer_expiry1.eq(near.dual)
            rows.append(near)
        print(k,'peer evidence assembled',flush=True)
    return pd.concat(rows,ignore_index=True).sort_values(['venue','t']).reset_index(drop=True)


def validate(past,side,condition,t):
    sample=past[past[condition]&past.dual.eq(side)]
    n=len(sample)
    days=((sample.t-t)//(7*DAY)).nunique()
    wins=int(sum(sample.truth==side))
    low=wilson(wins,n)
    on=n>=30 and days>=10 and wins/n>=.70 and low>.55
    return dict(n=n,weeks=days,right=wins,wilson=low,enabled=on)


def freeze(out):
    pin()
    f=all_inputs()
    raw=evidence(f)
    truth=f[KEY+['truth']]
    g=raw.merge(truth,on=KEY,validate='1:1')
    previous=read(PREC/'predictions/actions.csv.gz')
    fixed=g.drop(columns='truth').merge(previous[KEY+['block','week']],on=KEY,validate='1:1')
    assert len(fixed)==4977
    profile=[]
    for (k,t),part in fixed.groupby(['venue','block'],sort=False):
        past=g[(g.venue==k)&g.t.ge(t-180*DAY)&(g.t+HOUR<t)]
        for signal,flag in [('consensus','strict'),('stale','stale_strict')]:
            for s in (1,-1):
                fit=validate(past,s,signal,t)
                rows=part[part.dual==s].index
                fixed.loc[rows,flag]=fit['enabled']&fixed.loc[rows,signal]
                profile.append(dict(venue=k,block=t,condition=signal,side=s,**fit))
    for col in ('strict','stale_strict'):
        assert fixed[col].notna().all()
        fixed[col]=fixed[col].astype(bool)
    out.mkdir(parents=True,exist_ok=False)
    raw.to_csv(out/'evidence.csv.gz',index=False,compression=GZIP)
    fixed.to_csv(out/'actions.csv.gz',index=False,compression=GZIP)
    pd.DataFrame(profile).to_csv(out/'calibration.csv',index=False)


if __name__=='__main__':
    freeze(Path(sys.argv[1]))
