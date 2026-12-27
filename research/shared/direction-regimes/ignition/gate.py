"""Direction-neutral selection. No receipt, grade, future market or direction score is loaded."""
from pathlib import Path
import sys
import warnings
import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression

from near.archive import check,fingerprint
from near.inputs import DAY,MIN,csv
from premium.files import START,END,WINDOWS,dump
from first_move import train as parent

ROOT=Path(__file__).resolve().parent
BEGIN=WINDOWS['primary'][0]
COLS=['range60','range15','range1','increase15','increase1','abs15','abs1','sin','cos','weekend']
METHODS=['W','A','V','U','B','H']
LEARN=['W','A']
RANKED=LEARN+['V']


def verify(*names):
    for name in names:
        for line in (ROOT/(name+'.sha256')).read_text().splitlines():
            code,file=line.split()
            check(fingerprint(ROOT/file)==code,'changed '+file)


def features(k,t):
    i=(t-START)//MIN
    check(min(i)>=60 and max(i)<len(k),'feature dates')
    x=k[i[:,None]+np.arange(-60,1)]
    ok=(x[:,:,4]>0).all(1)
    hour,short,latest=x[:,:60],x[:,45:60],x[:,60:]
    def spread(z):
        low=z[:,:,2].min(1)
        return (z[:,:,1].max(1)-low)/low
    def total(z):
        return z[:,:,4].sum(1)
    def imbalance(z):
        return abs(2*z[:,:,5].sum(1)-total(z))/np.maximum(total(z),1)
    v=spread(hour)
    phase=(t%DAY)*(2*np.pi/DAY)
    a=[np.log1p(10000*r) for r in (v,spread(short),spread(latest))]
    a.extend([np.log1p(4*total(short)/np.maximum(1,total(hour))),
              np.log1p(15*total(latest)/np.maximum(1,total(short))),
              imbalance(short),imbalance(latest),np.sin(phase),np.cos(phase),((t//DAY+3)%7>=5)*1])
    return np.column_stack(a),ok,np.rint(v*1e8).astype('int64')


def none_before(k,i,start,duration,ref):
    section=k[i[:,None]+start+np.arange(duration)]
    return (section[:,:,1].max(1)*500<ref*501)&(section[:,:,2].min(1)*500>ref*499)


def targets(k,rows):
    i=(rows.t.to_numpy()-START)//MIN
    check(min(i)>=1 and max(i)+36<len(k),'market labels complete before cut')
    a=rows.J3.ne(0).values&rows.J6.ne(0).values
    w=a&none_before(k,i,0,6,k[i-1,3])&rows.J3.eq(rows.J6).values
    for lag in (3,6):
        w&=none_before(k,i,lag,5,k[i+lag,0])
        w&=rows['J'+str(lag)].eq(rows['E'+str(lag)]).values
    return w.astype(int),a.astype(int)


def fit(k,batch,start):
    check((batch.t+37*MIN<=start-DAY).all(),'embargo')
    x,ok,_=features(k,batch.t.to_numpy())
    w,a=targets(k,batch)
    z=pd.DataFrame(x[ok],columns=COLS)
    z.insert(0,'t',batch.t.to_numpy()[ok])
    z['W']=w[ok]
    z['A']=a[ok]
    mu=x[ok].mean(0)
    sd=x[ok].std(0)
    check((sd>0).all() and (z.W<=z.A).all(),'training population')
    model=dict(rows=int(len(z)),dropped=int(sum(~ok)),mu=mu.tolist(),sd=sd.tolist(),
               latest=int(z.t.max()+37*MIN))
    for m in LEARN:
        lr=LogisticRegression(C=.01,solver='lbfgs',fit_intercept=True,max_iter=500,tol=1e-12)
        with warnings.catch_warnings():
            warnings.simplefilter('error',ConvergenceWarning)
            lr.fit((x[ok]-mu)/sd,z[m])
        model[m]=np.r_[lr.intercept_,lr.coef_[0]].tolist()
        model[m+'_count']=int(z[m].sum())
    return model,z


def score(x,fit):
    design=np.column_stack([np.ones(len(x)),(x-fit['mu'])/fit['sd']])
    return {name:np.rint((design@fit[name])*1e8).astype('int64') for name in LEARN}


def rank(times,valid,values,ix):
    # Compare only with earlier candidates, even when a score is recomputed at a new block.
    start=np.searchsorted(times,times[ix]-120*DAY)
    past=values[start:ix][valid[start:ix]]
    n=len(past)
    below=int((past<=values[ix]).sum())
    return n,below,int(valid[ix] and (n<20 or 2*below>=n))


def screen(part,x,active,vol,fits):
    t=part.t.to_numpy()
    check((np.diff(t)>0).all(),'strict source ordering')
    records=[]
    for block,indices in part.groupby('block',sort=True).indices.items():
        batch=score(x[:indices[-1]+1],fits[block])
        batch['V']=vol
        for i in indices:
            row=dict(t=t[i],valid=int(active[i]),order=i+1,U_pass=1,
                     H_pass=int(part.panel.iloc[i]=='H'),B_pass=int(i<20 or i%2==0))
            for name,values in batch.items():
                n,num,selected=rank(t,active,values,i)
                row.update(hist=n)
                row[name+'_score']=int(values[i])
                row[name+'_below']=num
                row[name+'_pass']=selected
            records.append(row)
    check([r['t'] for r in records]==list(t),'ordered fit blocks')
    ans=part.merge(pd.DataFrame(records),on='t',validate='one_to_one')
    ans[COLS]=x
    return ans


def cooldown(times,gates):
    last=None
    why=[]
    for t,ok in zip(times,gates,strict=True):
        if not ok:
            why.append('reject')
        elif last is not None and t-last<60*MIN:
            why.append('cooldown')
        else:
            why.append('send')
            last=t
    return why


def load_data():
    parent.verify('TRAIN','LOCK')
    candidates=pd.read_csv(parent.ROOT/'locked/votes.csv.gz',usecols=['window','panel','block','t','O'])
    events=candidates[candidates.t>=BEGIN].sort_values('t').reset_index(drop=True)
    history=pd.read_csv(parent.ROOT/'locked/training.csv.gz',usecols=['t','panel','block','E3','E6','J3','J6'])
    check(events.t.is_unique and len(events)==1720 and (events.t+37*MIN<=END).all(),'whole candidate set')
    return events,history[history.block>=BEGIN]


def build(cache,out):
    verify('PLAN','MODEL')
    out.mkdir()
    events,history=load_data()
    k=parent.candles(cache)
    models=[]
    action=[]
    training=[]
    for name,rows in events.groupby('panel',sort=True):
        fits={}
        sub=rows.reset_index(drop=True)
        for cut in sorted(sub.block.unique()):
            batch=history[(history.block==cut)&(history.panel==name)]
            info,z=fit(k[:(cut-DAY-START)//MIN],batch,cut)
            fits[cut]=info
            models.append(dict(panel=name,block=int(cut),**info))
            z.insert(0,'block',cut)
            z.insert(0,'panel',name)
            training.append(z)
        x,active,vol=features(k,sub.t.to_numpy())
        action.append(screen(sub,x,active,vol,fits))
    slates=pd.concat(action,ignore_index=True).sort_values('t').reset_index(drop=True)
    check(slates.t.equals(events.t),'unaltered proposals')
    counts=[]
    for name in METHODS:
        state=name+'_state'
        slates[state]=cooldown(slates.t,slates[name+'_pass'])
        chosen=slates[slates[state]=='send']
        check(chosen.t.diff().dropna().ge(60*MIN).all(),'one shared cooldown')
        for win,g in slates.groupby('window'):
            selected=g[g[state]=='send']
            counts.append(dict(window=win,method=name,pool=len(g),send=len(selected),long=int(selected.O.eq(1).sum()),
                 short=int(selected.O.eq(-1).sum()),h=int(selected.panel.eq('H').sum()),p=int(selected.panel.eq('P').sum()),
                 cooldown=int(g[state].eq('cooldown').sum()),reject=int(g[state].eq('reject').sum())))
    tr=pd.concat(training,ignore_index=True)
    check(len(models)==12 and tr.t.is_unique,'block count')
    csv(tr,out/'training.csv.gz')
    dump(models,out/'models.json')
    csv(slates,out/'states.csv.gz')
    brief=pd.DataFrame(counts)
    csv(brief,out/'counts.csv')
    print('Training',len(tr),'test clocks',len(slates),'fits',2*len(models))
    print(brief.to_string(index=False))


if __name__=='__main__':
    build(*map(Path,sys.argv[1:]))
