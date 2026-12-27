"""Time-purged fit and decisions. Does not import or load any trade grades."""
from pathlib import Path
import sys
import warnings
import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from near.archive import check,fingerprint
from near.inputs import MIN,DAY,csv,ticks
from premium.files import START,END,EDGES,WINDOWS,bars,dump,require_files


ROOT=Path(__file__).resolve().parent
OLD=ROOT.parent
COLS=['ret15','flow15','ret1','flow1','location15','location1','pressure']
DIRECTIONS=['O','E','J','long','short','move15','reverse15','move1','reverse1']
H_HASH='c2d7127f17a23fdac4dcf21fd9743d28391ad712fc87264da2b8d99d68dee613'


def verify(*names):
    for name in names:
        for line in (ROOT/(name+'.sha256')).read_text().splitlines():
            h,f=line.split()
            check(fingerprint(ROOT/f)==h,'changed '+f)


def roster():
    require_files('LOCK')
    h=OLD/'delivery/selection.csv'
    check(fingerprint(h)==H_HASH,'H input')
    a=pd.read_csv(h).query('screen==1')[['t','direction']].rename(columns={'direction':'O'})
    b=pd.read_csv(OLD/'premium/locked/selected.csv').query('P_act==1')
    b=b.assign(O=np.sign(b.P))[['t','O']]
    c=pd.concat([a.assign(panel='H'),b.assign(panel='P')],ignore_index=True)
    for label,df in c.groupby('panel'):
        step,phase=(30,0) if label=='H' else (15,7)
        check((df.t%(step*MIN)==phase*MIN).all() and df.O.abs().eq(1).all(),'grid')
        check(df.t.diff().dropna().ge(60*MIN).all(),'roster order')
    check(c.t.is_unique and len(a)==737 and len(b)==1565,'fixed sample')
    return c


def candles(cache):
    data=np.empty(((END-START)//MIN,6),np.int64)
    seen=np.zeros(len(data),bool)
    for r,f,lo,hi in bars(cache,['perp']):
        i=(f.open_time.values-START)//MIN
        check(np.array_equal(i,np.arange((lo-START)//MIN,(hi-START)//MIN)),r.month)
        data[i,:4]=ticks(f[['open','high','low','close']],100)
        data[i,4:]=ticks(f[['volume','taker_buy_volume']],1000)
        check(not seen[i].any(),'duplicate month')
        seen[i]=True
    check(seen.all() and (data[:,:4]>0).all() and (data[:,4:]>=0).all() and
          (data[:,5]<=data[:,4]).all(),'price and size')
    return data


def group(x):
    a=x[:,0,0]
    b=x[:,-1,3]
    h=x[:,:,1].max(axis=1)
    lo=x[:,:,2].min(axis=1)
    v=x[:,:,4].sum(axis=1)
    u=x[:,:,5].sum(axis=1)
    return (b-a)*10000/a,(2*u-v)/np.maximum(v,1),(2*b-h-lo)/np.maximum(1,h-lo),v


def inputs(bars,i):
    check(len(i)>0 and min(i)>=15 and max(i)<len(bars),'no unavailable history')
    x=bars[i[:,None]+np.arange(-15,1)]
    r,s,z,v=group(x[:,:-1])
    a,b,c,q=group(x[:,-1:])
    quiet=x[:,-11:-1,1].max(axis=1)*500<=x[:,-11:-1,2].min(axis=1)*501
    valid=quiet&(x[:,:,4]>0).all(axis=1)
    feats=np.column_stack([r,s,a,b,z,c,b*np.minimum(5,15*q/np.maximum(v,1))])
    return feats,valid


def outcomes(k,i,lag):
    """Unsigned matches get no credit if the first minute hits both lines."""
    j=i+lag
    check(min(j)>=0 and max(j)+30<len(k),'label end')
    a=k[j,0]
    at_end=np.sign(k[j+30,0]-a)
    window=j[:,None]+np.arange(30)
    high=k[window,1]*500>=a[:,None]*501
    low=k[window,2]*500<=a[:,None]*499
    touch=high|low
    first=touch.argmax(1)
    row=np.arange(len(j))
    side=np.where(touch.any(1),high[row,first]*1-low[row,first]*1,0)
    return at_end,side,touch.any(1)&(side==0)


def training(k,block,panel):
    start=int((pd.Timestamp(block,unit='ms',tz='UTC')-pd.DateOffset(months=4)).value//10**6)
    step,off=(30,0) if panel=='H' else (15,7)
    t=np.arange(start+off*MIN,block-DAY-37*MIN+1,step*MIN)
    check(t[-1]+37*MIN<=block-DAY and t[0]>=start,'purge')
    i=(t-START)//MIN
    x,live=inputs(k,i)
    future=(k[i[:,None]+np.arange(1,37),4]>0).all(1)
    use=live&future
    check(use.sum()>100,'training support')
    z=pd.DataFrame(x[use],columns=COLS)
    z.insert(0,'t',t[use])
    z.insert(0,'block',block)
    z.insert(0,'panel',panel)
    for m in (3,6):
        e,j,tie=outcomes(k,i[use],m)
        z['E'+str(m)]=e
        z['J'+str(m)]=j
        z['tie'+str(m)]=tie*1
    return z,dict(start=start,total=len(t),quiet=int(live.sum()),excluded=int((live&~future).sum()),
                  used=int(use.sum()),latest_label_close=int(t[use][-1]+37*MIN))


def estimate(x,y):
    """Two Bernoulli rows per historical anchor with weights 1/2 each."""
    check(y.shape==(len(x),2),'paired targets')
    m=LogisticRegression(C=.01,tol=1e-12,solver='lbfgs',max_iter=500,fit_intercept=True)
    a=np.repeat(x,2,axis=0)
    with warnings.catch_warnings():
        warnings.simplefilter('error',ConvergenceWarning)
        m.fit(a,y.ravel().astype(int),sample_weight=np.full(len(a),.5))
    return np.r_[m.intercept_,m.coef_[0]]


def one(data,sub,candles):
    x=data[COLS].values
    mean=x.mean(0)
    std=x.std(0)
    check((std>0).all(),'feature variance')
    fitted=(x-mean)/std
    table=sub[['t','panel','O']].reset_index(drop=True).copy()
    f,valid=inputs(candles,(table.t.values-START)//MIN)
    table['valid']=valid*1
    table[COLS]=f
    table['long']=1
    table['short']=-1
    for h in ('15','1'):
        table['move'+h]=np.where(valid,np.sign(table['ret'+h]),0).astype(int)
        table['reverse'+h]=-table['move'+h]
    w=dict(mean=mean.tolist(),std=std.tolist())
    design=np.column_stack([np.ones(len(table)),(f-mean)/std])
    for name in ('J','E'):
        label=data[[name+'3',name+'6']].values
        heads=[estimate(fitted,label==s) for s in [1,-1]]
        w[name]=[v.tolist() for v in heads]
        raw=design@(heads[0]-heads[1])
        signed=np.where(valid,np.rint(raw*1e8),0).astype('int64')
        table[name+'_score']=signed
        table[name]=np.where(signed==0,table.O,np.sign(signed))
    return table,w


def build(cache,out):
    verify('PLAN','TRAIN')
    out.mkdir()
    clocks=roster()
    k=candles(cache)
    samples=[]
    fits=[]
    votes=[]
    for panel,batch in clocks.groupby('panel'):
        for begin,end in zip(EDGES[:-1],EDGES[1:],strict=True):
            sel=batch.loc[(batch.t>=begin)&(batch.t<end)]
            if not len(sel):
                check(panel=='H' and begin<EDGES[4],'empty panel')
                continue
            # Future labels stop at the one-day embargo. Inference indexes only to T.
            train,info=training(k[:(begin-DAY-START)//MIN],begin,panel)
            z,w=one(train,sel,k)
            win,=[a for a,(x,y) in WINDOWS.items() if x<=begin<y]
            z.insert(0,'window',win)
            z.insert(1,'block',begin)
            samples.append(train)
            fits.append(dict(panel=panel,block=begin,**info,**w))
            votes.append(z)
    actions=pd.concat(votes,ignore_index=True)
    tr=pd.concat(samples,ignore_index=True)
    check(actions.t.is_unique and set(actions.t)==set(clocks.t),'all proposals')
    check(tr.t.is_unique and (tr.t+37*MIN<=tr.block-DAY).all(),'distinct training blocks')
    check((actions.t>=actions.block).all() and (actions.t<END).all(),'test bounds')
    csv(tr,out/'training.csv.gz')
    csv(actions,out/'votes.csv.gz')
    dump(fits,out/'fits.json')
    brief=actions.assign(n=1,changed=actions.J.ne(actions.O),different=actions.J.ne(actions.E),
                         fallback_J=actions.J_score.eq(0),fallback_E=actions.E_score.eq(0))
    result=brief.groupby(['window','panel']).agg(n=('n','sum'),inputs=('valid','sum'),changed=('changed','sum'),
               different=('different','sum'),fallback_J=('fallback_J','sum'),fallback_E=('fallback_E','sum'),
               longs=('J',lambda v:sum(v==1))).reset_index()
    csv(result,out/'counts.csv')
    print('Rows',len(tr),'blocks',len(fits),'models',len(fits)*4)
    print(result.to_string(index=False))


if __name__=='__main__':
    build(*map(Path,sys.argv[1:]))
