"""The sole input discrepancy, four public trade summaries and a separate state replay."""
import io
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.archive import HOST,check,obtain
from near.inputs import csv,raw,ticks,utc
from near.price.inputs import ROOT,MIN,START,DAY,TEST,END,BLOCKS,candles,make
from near.price.predict import decide
from near.predict import project,protect

DATE='2024-07-11'
T=utc(DATE)
AT=T+503*MIN
PINS={
 'klines':'97bd95bcdc47af333e845d2a4d082601aacde639631a0de33ece1c4345aaa886',
 'aggTrades':'25053029ae54eb2b8ecabb84dc93db47b55867411082cc097c13f7baaff46c58',
 'trades':'d1fd1d516c6ad492efb615c056103a654abfe787f7353252ebc3bb893a8e725c'}
COLS=['open','high','low','close','size','buy','count']


def retrieve(cache):
    cache.mkdir(exist_ok=True,parents=True)
    refs=[]
    for k,digest in PINS.items():
        asset='1m' if k=='klines' else k
        prefix='1m/' if k=='klines' else ''
        url=HOST+'daily/'+k+'/BTCUSDT/'+prefix+'BTCUSDT-'+asset+'-'+DATE+'.zip'
        refs.append(obtain(cache,(k,DATE,url,digest)))
    return pd.DataFrame(refs,columns=['source','date','url','sha256','status','bytes','expanded'])


def rebuild(path,agg=False):
    """Group at the timestamp of the actual record. Aggregation can cross minute boundaries."""
    qty='quantity' if agg else 'qty'
    tick='transact_time' if agg else 'time'
    order='agg_trade_id' if agg else 'id'
    fields=[qty,tick,order,'price','is_buyer_maker']
    acc=[]
    last_id=0
    last_time=0
    gaps=0
    for part in pd.read_csv(path,usecols=fields,chunksize=200000,float_precision='round_trip'):
        ids=part[order].to_numpy()
        epoch=part[tick].to_numpy()
        check(ids[0]>last_id and (np.diff(ids)>0).all(),'trade id order')
        check(epoch[0]>=last_time and (np.diff(epoch)>=0).all(),'time order')
        gaps+=int(last_id>0 and ids[0]>last_id+1)+int(sum(np.diff(ids)>1))
        last_id=ids[-1]
        last_time=epoch[-1]
        check((epoch>=T).all() and (epoch<T+DAY).all(),'inside day')
        check(part.is_buyer_maker.isin([True,False]).all(),'maker status')
        amount=ticks(part[[qty]],1000)[:,0]
        price=ticks(part[['price']],100)[:,0]
        buy=amount*(~part.is_buyer_maker.to_numpy(bool))
        d=pd.DataFrame(dict(at=epoch//MIN*MIN,px=price,amount=amount,buy=buy))
        a=d.groupby('at',sort=True).agg(open=('px','first'),high=('px','max'),low=('px','min'),
                         close=('px','last'),size=('amount','sum'),buy=('buy','sum'),count=('px','size'))
        acc.append(a)
    out=pd.concat(acc).groupby(level=0).agg(dict(zip(COLS,['first','max','min','last','sum','sum','sum'],strict=True)))
    check(np.array_equal(out.index,np.arange(T,T+DAY,MIN)),'missing minutes')
    return out[COLS].to_numpy(int),gaps


def redo(f,weights):
    """Recompute the complete ranking history under the same rounded, frozen coefficients."""
    out=[]
    for start,end in zip(BLOCKS[:-1],BLOCKS[1:],strict=True):
        group=f[(f.t>=start-30*DAY)&(f.t<end)].copy()
        ok=(group.quiet==1)&(group.before==1)
        for key in ('P','J'):
            support=ok if key=='P' else ok&group.later.eq(1)
            group[key]=np.where(support,project(group,weights[str(start)][key]),0)
        v=abs(group.P.to_numpy())
        ts=group.t.to_numpy()
        size=np.zeros(len(group),int)
        count=size.copy()
        for i in np.flatnonzero((ts>=start)&(v>0)):
            sample=v[np.searchsorted(ts,ts[i]-30*DAY):i]
            rank=sample[sample!=0]
            size[i]=len(rank)
            count[i]=np.count_nonzero(rank<=v[i])
        group['hist']=size
        group['le_count']=count
        group['block']=start
        out.append(group[group.t>=start])
    return decide(pd.concat(out,ignore_index=True))


def change(k,alternative,out):
    first=(T-START)//MIN
    check((alternative[:,4]>0).all(),'empty trade day')
    labels=pd.read_csv(ROOT/'inputs/train.csv.gz')
    check(not ((labels.t-15*MIN<T+DAY)&(labels.t+37*MIN>T)).any(),'training overlaps')
    f=pd.read_csv(ROOT/'inputs/rows.csv.gz',float_precision='round_trip')
    focus=((f.t+2*MIN>T)&(f.t-15*MIN<T+DAY))
    weights=json.loads((ROOT/'locked/coefficients.json').read_text())
    locked=pd.read_csv(ROOT/'locked/actions.csv.gz').set_index('t')
    keys=['P','J','renew','hist','le_count','untouched','P_act','Q_act','Q_reason']
    replay=redo(f,weights).set_index('t')
    pd.testing.assert_frame_equal(replay[keys],locked[keys],check_exact=True)
    k[first:first+1440]=alternative
    revised=make(k,f.t[focus].to_numpy())
    # Use the same serialization precision that was applied before the registered fit.
    revised=pd.read_csv(io.StringIO(revised.to_csv(index=False,float_format='%.14g')),float_precision='round_trip')
    f.loc[focus,revised.columns]=revised.to_numpy()
    other=redo(f,weights).set_index('t')
    diff=other[keys].ne(locked[keys])
    rows=pd.concat([locked[keys].add_prefix('base_'),other[keys].add_prefix('raw_')],axis=1)
    csv(rows[diff.any(axis=1)].reset_index(),out/'changed.csv')
    result={k:int(diff[k].sum()) for k in keys}
    for name in ['P','J','Q']:
        key=('Q' if name=='Q' else 'P')+'_act'
        sel=locked[key].eq(1)
        now=other[key].eq(1)
        z='renew' if name=='J' else 'P'
        result[name+'_different_sent_sign']=int((sel&now&(np.sign(locked[z])!=np.sign(other[z]))).sum())
        result[name+'_inserted']=int((now&~sel).sum())
        result[name+'_deleted']=int((~now&sel).sum())
    return result


def run(market,cache,out):
    protect('PRICE_MARKET','PRICE_LOCK','PRICE_INPUTS')
    out.mkdir()
    csv(retrieve(cache),out/'archives.csv')
    k=candles(market)
    index=(T-START)//MIN
    month=k[index:index+1440]
    bar=raw(cache/('klines-'+DATE+'.zip'))
    check(np.array_equal(bar.open_time,np.arange(T,T+DAY,MIN)),'daily grid')
    day=np.c_[ticks(bar[['open','high','low','close']],100),ticks(bar[['volume','taker_buy_volume']],1000),
              bar['count'].to_numpy(int)]
    trades,gaps=rebuild(cache/('trades-'+DATE+'.zip'))
    agg,agaps=rebuild(cache/('aggTrades-'+DATE+'.zip'),True)
    prior=pd.read_csv(ROOT/'market/mismatches.csv')
    check(prior['at'].tolist()==[AT],'exception timestamp')
    for prefix,tape in [('official_',month),('tape_',trades)]:
        check(np.array_equal(tape[503],prior[[prefix+c for c in COLS]].to_numpy()[0]),'record changed')
    frames=[]
    info=dict(raw_gaps=gaps,aggregate_gaps=agaps,minutes=1440)
    for tag,arr in [('month',month),('day',day),('trades',trades),('aggregates',agg)]:
        fields=6 if tag=='aggregates' else 7
        info[tag+'_against_month']=int((month[:,:fields]!=arr[:,:fields]).any(1).sum())
        info[tag+'_against_raw']=int((trades[:,:fields]!=arr[:,:fields]).any(1).sum())
        info[tag+'_total_mbtc']=int(arr[:,4].sum())
        info[tag+'_buy_mbtc']=int(arr[:,5].sum())
        frames.append(pd.DataFrame(arr,columns=COLS).assign(source=tag,at=np.arange(T,T+DAY,MIN)))
    frame=pd.concat(frames,ignore_index=True).sort_values(['at','source'])
    csv(frame,out/'minutes.csv.gz')
    csv(frame[frame['at']==AT],out/'target.csv')
    info['replay']=change(k,trades,out)
    (out/'checks.json').write_text(json.dumps(info,indent=2,sort_keys=True)+'\n')
    print(info)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
