"""Read the original public decimal archives and the two upstream rosters independently."""
from datetime import datetime,timezone
from pathlib import Path
from math import cos,sin,pi,log1p
import json
import sys
import numpy as np
import pandas as pd
from premium.files import check,dump
from first_move.verify_fit import raw,BASE,MINUTE,D,bounds,solve,expected_clocks
from .gate import ROOT,verify

KEYS='range60 range15 range1 increase15 increase1 abs15 abs1 sin cos weekend'.split()
DAY0=int(datetime(2023,12,1,tzinfo=timezone.utc).timestamp())*1000
RECENT=int(datetime(2026,6,1,tzinfo=timezone.utc).timestamp())*1000


def visible(m,t):
    j=(t-BASE)//MINUTE
    h=m[j-60:j]
    r=h[-15:]
    current=m[j:j+1]
    if not (h[:,4]>0).all() or not current[0,4]:
        return None,0
    def spread(a):
        return int(max(a[:,1]))/int(min(a[:,2]))-1
    def abs_net(a):
        return abs(2*int(sum(a[:,5]))/int(sum(a[:,4]))-1)
    z=datetime.fromtimestamp(t/1000,timezone.utc)
    angle=pi*(z.hour*60+z.minute)/720
    f=[log1p(spread(a)*10000) for a in (h,r,current)]
    f.extend([log1p(r[:,4].mean()/h[:,4].mean()),log1p(current[0,4]/r[:,4].mean()),abs_net(r),abs_net(current),
              sin(angle),cos(angle),float(z.weekday()>4)])
    lo=int(min(h[:,2]))
    return f,round((int(max(h[:,1]))-lo)*100000000/lo)


def touched(candles,price):
    for i,c in enumerate(candles):
        u=int(c[1])*1000>=price*1002
        d=int(c[2])*1000<=price*998
        if u or d:
            return i,int(u)-int(d)
    return -1,0


def labels(m):
    before=touched(m[1:7],int(m[0,3]))[0]
    dirs=[]
    ready=before<0
    for lag in [3,6]:
        candles=m[1+lag:]
        start=int(candles[0,0])
        idx,side=touched(candles[:30],start)
        ready=ready and idx>=5 and (int(candles[30,0])-start)*side>0
        dirs.append(side)
    return int(ready and dirs[0]==dirs[1]),int(0 not in dirs)


def train_rows(m,source,cut):
    step,delta=(30,0) if source=='H' else (15,7)
    for t in range(bounds(cut)+delta*MINUTE,cut-D,step*MINUTE):
        if t+37*MINUTE>cut-D:
            break
        j=(t-BASE)//MINUTE
        prev=m[j-10:j]
        if max(prev[:,1])*1000>min(prev[:,2])*1002:
            continue
        if (m[j-60:j+37,4]==0).any():
            continue
        features,_=visible(m,t)
        w,a=labels(m[j-1:j+37])
        yield t,*features,w,a


def check_fits(m):
    fixed=json.loads((ROOT/'locked/models.json').read_text())
    tr=pd.read_csv(ROOT/'locked/training.csv.gz')
    models={}
    drift=err=0.
    total=0
    for record in fixed:
        pnl,t=record['panel'],record['block']
        tab=tr[(tr.panel==pnl)&(tr.block==t)]
        alt=pd.DataFrame(train_rows(m,pnl,t),columns=['t',*KEYS,'W','A'])
        check(len(alt)==len(tab)==record['rows'] and max(alt.t)+37*MINUTE<=t-D,'training gap')
        for col in ['t','W','A']:
            check(alt[col].to_list()==tab[col].to_list(),'rebuilt '+col)
        x=alt[KEYS].to_numpy()
        total+=len(alt)
        err=max(err,float(abs(x-tab[KEYS].values).max()))
        mu=x.mean(0)
        sd=x.std(0)
        local={}
        for name in ('W','A'):
            beta=solve((x-mu)/sd,alt[name].values)
            drift=max(drift,float(abs(beta-record[name]).max()))
            local[name]=(beta[0]-mu@(beta[1:]/sd),beta[1:]/sd)
            check(int(alt[name].sum())==record[name+'_count'],'training class')
        models[pnl,t]=local
    check(total==len(tr) and len(models)==12 and err<1e-9 and drift<1e-4,'independent fit')
    return models,total,err,drift


def verify_actions(m,models):
    actions=pd.read_csv(ROOT/'locked/states.csv.gz')
    full={t:(src,s) for src in ('H','P') for t,s in expected_clocks(src).items() if t>=DAY0}
    check(list(actions.t)==sorted(full),'original roster')
    stored=actions.set_index('t').to_dict('index')
    prior={'H':[],'P':[]}
    counters={'H':0,'P':0}
    last={k:-1 for k in 'WAVHUB'}
    maxdiff=0
    rank_deviation=0
    for t in sorted(full):
        origin,direction=full[t]
        r=stored[t]
        check((r['panel'],r['O'])==(origin,direction) and
              r['window']==('primary' if t<RECENT else 'recent'),'original direction')
        block=max(c for source,c in models if source==origin and c<=t)
        check(block==r['block'],'latest eligible fit')
        v,vol=visible(m,t)
        if v is not None:
            check(max(abs(a-r[k]) for a,k in zip(v,KEYS,strict=True))<1e-9,'decision features')
        counters[origin]+=1
        idx=counters[origin]
        check(idx==r['order'] and bool(r['valid'])==(v is not None),'index')
        prior[origin]=[q for q in prior[origin] if q[0]>=t-120*D]
        book=prior[origin]
        n=len(book)
        check(n==r['hist'],'left-only history')
        gates=dict(H=origin=='H',B=idx<=20 or idx%2==1,U=True)
        for k in ['V','A','W']:
            if v is None:
                gates[k]=False
                continue
            def predict(values,span):
                if k=='V':
                    return span
                a,b=models[origin,block][k]
                return round(float(a+np.dot(values,b))*1e8)
            score=predict(v,vol)
            maxdiff=max(maxdiff,abs(score-r[k+'_score']))
            count=sum(predict(h,span)<=score for _,h,span in book)
            gates[k]=n<20 or count>=(n+1)//2
            rank_deviation+=int(count!=r[k+'_below'])
        for k,good in gates.items():
            outcome='reject'
            if good:
                outcome='cooldown' if last[k]>t else 'send'
                if outcome=='send':
                    last[k]=t+3600000
            check((int(good),outcome)==(r[k+'_pass'],r[k+'_state']),f'decision {k} {t}')
        if v is not None:
            book.append((t,v,vol))
    counts=pd.read_csv(ROOT/'locked/counts.csv')
    for row in counts.itertuples():
        g=actions[actions.window==row.window]
        reasons=g[row.method+'_state']
        sel=g[reasons=='send']
        check([len(g),len(sel),sum(sel.O==1),sum(sel.O==-1),sum(sel.panel=='H'),sum(sel.panel=='P'),
              sum(reasons=='cooldown'),sum(reasons=='reject')]==list(row)[3:],'selection counts')
    return len(actions),int(maxdiff),rank_deviation


def audit(cache,out):
    verify('LOCK','MODEL')
    m=raw(cache)
    models,train,xerr,perr=check_fits(m)
    rows,delta,ranks=verify_actions(m,models)
    info=dict(raw_minutes=len(m),training=train,fits=2*len(models),candidates=rows,
              methods=6,reasons_checked=6*rows,changed_decisions=0,changed_rank_counts=ranks,
              max_input_error=xerr,max_parameter_error=perr,max_score_difference=delta)
    dump(info,out)
    print(info)


if __name__=='__main__':
    audit(*map(Path,sys.argv[1:]))
