from pathlib import Path
import math
import numpy as np
import pandas as pd

root=Path(__file__).resolve().parent
source=root.parents[2]
step=300000
dt=60000
slot=480*dt
votes=pd.read_csv(root/'locked.csv.gz')
events=pd.read_csv(root/'events.csv.gz')
prior=pd.read_csv(source/'shared/w11-expansion/inputs/earlier.csv.gz',float_precision='round_trip')
fields='period,venue,h,delay,n,hits,net14,net30'.split(',')
records=[]
for venue in ('bn','okx'):
    files=['binance.bin',10,'minute.npz'] if venue=='bn' else ['okx.bin',9,'okx-minute.npz']
    tape=np.fromfile(source/files[0],'<f8').reshape(-1,files[1])
    yr={int(x[0])+step:x[4] for x in tape if x[5]>0}
    valid=prior[(prior.venue==venue)&(prior.v>0)]
    early=dict(zip(valid.t+step,valid.c))
    rec=pd.read_csv(root.parent/'d8/flow/inputs'/(venue+'.csv.gz'),float_precision='round_trip')
    assert (rec.volume>0).all()
    recent=dict(zip(rec.t,rec.close))
    mins=np.load(source/files[2])
    minute=mins['c'] if venue=='bn' else mins['a'][:,:,6]
    np.testing.assert_array_equal(minute[:,-1],tape[-len(minute):,4])
    minute_dict=dict(zip(np.arange(int(tape[-len(minute),0])+dt,int(tape[-1,0])+step+1,dt),minute.ravel()))
    rates=pd.read_csv(source/'codex-b/data'/(venue+'-funding.csv'),float_precision='round_trip')
    add=pd.read_csv(source/'codex-b/versions/last-funding.csv',float_precision='round_trip').query('venue==@venue')
    marks={int(e[0])+step:e[-1] for e in tape}
    funding={}
    for item in pd.concat([rates,add],ignore_index=True).itertuples(index=False):
        clock=round(item.ts_ms/slot)*slot
        assert abs(clock-item.ts_ms)<1001
        if clock not in marks: continue
        funding[clock]=item.rate*(item.mark if np.isfinite(item.mark) else marks[clock])
    for period,px in [('prior',early),('year',yr),('90d',minute_dict),('recent',recent)]:
        for h in (30,45,60):
            if period in ('prior','year'):
                sel=events[(events.period==period)&(events.venue==venue)]
                points=list(zip(sel.start,sel.side))
            else:
                sel=votes[(votes.period==period)&(votes.venue==venue)&(votes.h==h)&(votes.t9!=0)]
                points=list(zip(sel.t,sel.t9))
            for delay in ((0,2,5) if period=='90d' else (0,5)):
                gains=[[],[]]
                hits=0
                n=0
                for t,s in points:
                    start=t+delay*dt
                    end=start+h*dt
                    if start not in px or end not in px: continue
                    a,b=px[start],px[end]
                    hits+=int((b-a)*s>0)
                    n+=1
                    # Dollar paid by a long on one BTC when a funding boundary is passed.
                    fund=sum(funding[j] for j in range((start//slot+1)*slot,end+1,slot)) if period=='90d' else 0.
                    buy,sell=(a,b) if s>0 else (b,a)
                    for i,(slip,fee) in enumerate(((.0002,.0005),(.0005,.001))):
                        debit=buy*(1+slip)*(1+fee)
                        credit=sell*(1-slip)*(1-fee)
                        gains[i].append(10000*(credit-debit-s*fund)/a)
                if n<len(points): print('excluded',venue,period,h,delay,len(points)-n)
                records.append([period,venue,h,delay,n,hits]+[math.fsum(g)/n for g in gains])
ref=pd.DataFrame(records,columns=fields).set_index(fields[:4]).sort_index()
summary=pd.read_csv(root/'results/summary.csv').query("period!='extra'").rename(columns={'t9_net14':'net14','t9_net30':'net30'})
events=pd.read_csv(root/'results/annual.csv')
score=pd.concat([summary[fields],events[fields]]).set_index(fields[:4]).sort_index()
assert ref.index.equals(score.index) and len(score)==54
np.testing.assert_array_equal(ref[['n','hits']],score[['n','hits']])
np.testing.assert_allclose(ref[['net14','net30']],score[['net14','net30']],rtol=0,atol=5.01e-9)
print('PASS independent cost and count checks for 54 groups')
