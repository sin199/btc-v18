"""Historical labels at the last allowed closed minute. No outcomes are used."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from near.archive import HERE,check
from near.inputs import START,MIN,bars,csv
from near.predict import protect
from near.price.inputs import START as PRIOR,candles
from near.arrival.state import Candle,classify

DST=HERE/'arrival'


def windows(old,current):
    history=pd.read_csv(HERE/'price/locked/selected.csv')
    offset=pd.read_csv(HERE/'locked/selected.csv')
    original=pd.read_csv(HERE/'locked/core.csv.gz')
    yield 'P30',history[history.P_act==1],'P',old,PRIOR
    yield 'P6',offset[offset.P_all_act==1],'P',current,START
    yield 'N6',offset[offset.N_act==1],'N',current,START
    yield 'G0',original[original.phase==0],'G',current,START
    yield 'G15',original[original.phase==15],'G',current,START


def annotate(rows,field,k,start):
    check((np.diff(rows.t)>=60*MIN).all(),'cadence')
    for r in rows.itertuples():
        i=(r.t-start)//MIN
        check(k[i-1,3]==r.prior_close and np.sign(getattr(r,field))!=0,'reference')
        control=int(np.sign(k[i-15,0]-k[i-1,3]))
        for lag in (180,360):
            for reserve in (60,120):
                stop=i+(lag-reserve)//60
                obs=[Candle(start+j*MIN,start+(j+1)*MIN,*map(int,k[j,:5])) for j in range(i,stop)]
                st=classify(r.t,r.t+lag*1000,reserve,r.prior_close,obs)
                yield dict(t=r.t,lag=lag,reserve=reserve,pred=int(np.sign(getattr(r,field))),fade=control,
                      prior=r.prior_close,state=st.kind,asof=st.observed_until,first=st.first_minute,
                      last=st.last_price,warning_side=st.warning_side)


def run(early,late,out):
    protect('PRICE_LOCK','PREDICTIONS','ARRIVAL_PLAN')
    f=[]
    for name,rows,field,k,start in windows(candles(early),bars(late)):
        group=pd.DataFrame(annotate(rows,field,k,start)).assign(group=name)
        check(len(group)==4*len(rows) and (group['asof']<=group.t+1000*(group.lag-group.reserve)).all(),'available')
        f.append(group)
    status=pd.concat(f,ignore_index=True)
    csv(status,out)
    print(status.groupby(['group','lag','reserve','state']).size().unstack(fill_value=0).to_string())


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
