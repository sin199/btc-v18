"""Keep the signed forecast locked. Decompose what was already known and what came later."""
from pathlib import Path
import sys
import pandas as pd
import numpy as np
from near.archive import check,HERE
from near.inputs import csv
from near.predict import protect
from spot.judgment import marks,totals,wave_responses

FOLDER=HERE/'arrival'
SIDES=[('all',0),('long',1),('short',-1)]


def split(f):
    x=f.state.to_numpy()
    yield 'all',np.ones(len(f),bool)
    for key in ('moved','near','inside','unknown'):
        yield key,x==key
    yield 'not_moved',np.isin(x,['near','inside'])


def ratio(a,b):
    return a/b if b else np.nan


def confusion(frame,previous):
    near=frame.state.eq('near').to_numpy()
    far=frame.state.eq('inside').to_numpy()
    stats={}
    for title,a in [('tp',near&previous),('fp',near&~previous),('fn',far&previous),('tn',far&~previous)]:
        stats[title]=int(a.sum())
    n=int(sum(near|far))
    stats.update(known=int(frame.state.eq('moved').sum()),total=len(frame),pending=n,
                 actual=int(previous.sum()),flagged=int(near.sum()),flag_rate=ratio(int(sum(near)),n),
                 near_rate=ratio(stats['tp'],sum(near)),inside_rate=ratio(stats['fn'],sum(far)),
                 base_rate=ratio(stats['tp']+stats['fn'],n),recall=ratio(stats['tp'],stats['tp']+stats['fn']))
    return stats


def dataset(folder,early):
    file='quotes.csv.gz' if early else 'anchors.csv.gz'
    q=pd.read_csv(folder/'market'/file,float_precision='round_trip').set_index(['lag','t'])
    w=pd.read_csv(folder/'market/waves.csv')
    return q,w


def run(out):
    protect('ARRIVAL_STATES','PRICE_MARKET','PRICES')
    out.mkdir()
    s=pd.read_csv(FOLDER/'states.csv.gz')
    markets={True:dataset(HERE/'price',True),False:dataset(HERE,False)}
    summary,monthly,performance,recall,ledger=[],[],[],[],[]
    for (name,d,r),sub in s.groupby(['group','lag','reserve'],sort=True):
        early=name=='P30'
        quotes,waves=markets[early]
        f=sub.reset_index(drop=True)
        t=f.t.to_numpy()
        dates=pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m').to_numpy()
        months=pd.period_range('2023-12','2026-05',freq='M') if early else pd.period_range('2026-06','2026-11',freq='M')
        q=quotes.loc[d].loc[t].reset_index().assign(lag=d)
        stamp=dict(group=name,lag=d,reserve=r)
        previous=q.pre_sec.to_numpy()>=0
        prior=previous&(q.pre_sec.to_numpy()<d-r)
        recognized=f.state.eq('moved').to_numpy()
        known=f.state.ne('unknown').to_numpy()
        check((recognized[known]==prior[known]).all(),'pre-move disagrees with trade path')
        check(np.array_equal(q.pre_sec[recognized].to_numpy()//60,f['first'].to_numpy()[recognized]),'first hit minute')
        performance.append(dict(**stamp,**confusion(f,previous)))
        side=f.pred.to_numpy()
        data=marks(side,q)
        signals={'up':np.ones(len(f),int),'down':-np.ones(len(f),int),'fade15':f.fade.to_numpy()}
        rival={k:marks(sig,q) for k,sig in signals.items()}
        ledger.append(f.assign(previous=previous*1,pre_sec=q.pre_sec,late_touch=(previous&~prior)*1,
                               correct=data['right']*1,strict=data['early']*1,net_bp=data['net_bp'],
                               entry=q.entry,end=q.end,stress_bp=data['stress_bp']))
        for phase,use in split(f):
            keys=dict(**stamp,status=phase)
            for label,direction in SIDES:
                keep=use&(side==direction) if direction else use
                stats=totals(data,keep)
                for k,competitor in rival.items():
                    alt=totals(competitor,keep)
                    stats[k+'_right']=alt['right']
                    stats[k+'_net_bp']=alt['net_bp']
                summary.append(dict(**keys,prediction=label,**stats,per_month=stats['n']/len(months),
                            already_known=int(sum(keep&recognized)),in_transit=int(sum(keep&previous&~prior))))
            for m in months.astype(str):
                keep=use&(dates==m)
                monthly.append(dict(**keys,month=m,n=int(keep.sum()),right=int(sum(keep&data['right'])),
                                    long=int(sum(keep&(side==1))),early=int(sum(keep&data['early'])),
                                    previous=int(sum(keep&previous))))
            for shift in (0,59):
                res=wave_responses(t,side,use,d,waves,shift)
                for label,z in SIDES:
                    score=waves.side.to_numpy()*res
                    if z:
                        score=score[waves.side==z]
                    recall.append(dict(**keys,shift=shift,market=label,waves=len(score),
                           aligned=int(sum(score==1)),opposite=int(sum(score==-1)),miss=int(sum(score==0))))
    for file,rows in [('summary.csv',summary),('recall.csv.gz',recall),('monthly.csv.gz',monthly),
                       ('confusion.csv',performance)]:
        csv(pd.DataFrame(rows),out/file)
    csv(pd.concat(ledger,ignore_index=True),out/'ledger.csv.gz')
    print(pd.DataFrame(performance).query("group=='P30'").to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
