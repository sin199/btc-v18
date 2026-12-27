"""Re-open the two sets of audited trade seconds and independently reconstruct the price paths."""
from decimal import Decimal
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from near.archive import check,pinned
from spot.source import pinned as older
from spot.prints.collect import windows as old_windows
from premium.tape import windows as new_windows
from premium.audit_clock import raw_rows
from premium.files import require_files,dump
from .train import ROOT,OLD,verify

STEP=60000
FUND=480*STEP
MARKET=['entry','end','pre_sec','hit_sec','first_side']


def settle(cache):
    rate={}
    entry={}
    for name,row in raw_rows(cache,['fee','mark']):
        stamp=int(row[0])
        if name=='fee':
            key=(stamp+FUND//2)//FUND*FUND
            check(key not in rate and abs(stamp-key)<=1000 and row[1]=='8','funding rate')
            rate[key]=Decimal(row[2])
        elif stamp%FUND==FUND-STEP:
            check(stamp+STEP not in entry,'duplicate reference mark')
            entry[stamp+STEP]=Decimal(row[4])
    return {t:float(rate[t]*entry[t]) for t in rate.keys()&entry.keys()}


def first(series,px):
    if not px:
        return -1,0
    up=np.flatnonzero((series[:,2]>=((px*1002+999)//1000))&(series[:,7]>0))
    down=np.flatnonzero((series[:,3]<=(px*998//1000))&(series[:,7]>0))
    high=int(up[0]) if len(up) else len(series)
    low=int(down[0]) if len(down) else len(series)
    if min(high,low)==len(series):
        return -1,0
    return min(high,low),int(high<low)-int(low<high)


def reconstruct(t,x,previous,charges):
    active=x[x[:,7]>0]
    def price(ms):
        values=active[(active[:,0]>=ms)&(active[:,0]<ms+10000)]
        return int(values[0,1]) if len(values) else 0
    for delay in (180,360):
        start=t+delay*1000
        stop=start+30*STEP
        a,b=price(start),price(stop)
        early,_=first(x[:delay],previous)
        offset,side=first(x[delay:delay+1800],a)
        settle_ms=(start//FUND+1)*FUND
        charge=charges[settle_ms] if settle_ms<=stop else 0.
        yield t,delay,a,b,early,offset,side,charge,int(settle_ms<=stop)


def collect(cache):
    require_files('ARRIVAL_GRID','MARKET','H_CHECK','RECEIPTS')
    costs=settle(cache/'market')
    previous=pd.read_csv(older('tape/locked/inputs.csv')).query('screen==1').set_index('t').previous.to_dict()
    quotes=[]
    ts,x=old_windows(cache/'hcache',pinned('spot/prints/rollup.csv'),'perp',2170)
    for t,row in zip(ts,x,strict=True):
        if t in previous:
            quotes.extend(reconstruct(int(t),row,int(previous[t]),costs))
    del x
    f,x=new_windows(cache/'tape')
    for c,row in zip(f.itertuples(),x,strict=True):
        if c.P_act==1:
            quotes.extend(reconstruct(c.t,row,c.prior_close,costs))
    del x
    table=pd.DataFrame(quotes,columns=['t','lag',*MARKET,'amount','settled']).set_index(['t','lag']).sort_index()
    check(len(table)==4604 and table.index.is_unique,'coverage')
    a=pd.read_csv(OLD/'premium/arrival/grid.csv.gz')
    a=a[a.lag.isin([180,360])].set_index(['t','lag']).rename(columns={'side':'first_side'}).loc[table.index]
    for col in ['entry','end','first_side','hit_sec']:
        check(table[col].equals(a[col]),'RG14 price table '+col)
    return table


def audit(cache,out):
    verify('LOCK','RESULTS')
    truth=collect(cache)
    rows=pd.read_csv(ROOT/'results/ledger.csv.gz',float_precision='round_trip')
    view=rows.set_index(['t','lag'])
    check(len(view)==9*len(truth) and view.groupby(level=[0,1]).size().eq(9).all(),'nine methods')
    pairs=truth.loc[view.index]
    check(np.array_equal(view[MARKET].values,pairs[MARKET].values),'trade prices or first touch')
    vote=view.direction.to_numpy()
    known=(pairs.entry.to_numpy()>0)&(pairs.end.to_numpy()>0)&(vote!=0)
    start=pairs.entry.values[known]
    finish=pairs.end.values[known]
    gross=vote[known]*10000*(finish-start)/start
    cost=vote[known]*1e6*pairs.amount.values[known]/start
    fees=(start+finish)/start
    compare={'gross_bp':gross,'funding_bp':cost,'net_bp':gross-cost-7*fees,'stress_bp':gross-cost-15*fees}
    check(np.array_equal(view.priced,known),'missing')
    check((view.positive.values[known]==(compare['net_bp']>0)).all() and
          not view.positive.values[~known].any(),'net sign')
    deviations={}
    for name,values in compare.items():
        err=float(abs(values-view[name].values[known]).max())
        check(err<1e-8 and np.isnan(view[name].values[~known]).all(),'cost '+name)
        deviations[name]=err
    report=dict(price_pairs=len(truth),missing_pairs=int(((truth.entry==0)|(truth.end==0)).sum()),
                charge_pairs=int(truth.settled.sum()),graded_rows=len(view),net_observations=int(known.sum()),
                max_abs_error_bp=deviations)
    dump(report,out)
    print(report)


if __name__=='__main__':
    audit(*map(Path,sys.argv[1:]))
