"""Public UTC-day integrity register. Never infer whether missing IDs represent trades."""
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd

from ..files import (HERE,HOST,check,START,DAY,MIN,utc,bars,require_files,dump,csv,
                     fetch,obtain,ticks)
from ..tape import records,seconds
from .month import read_month

FOCUS={
    '2023-01-23':'3d6507a471872bd90a16957bf46d383ee09f6c37d5f2659194a75c58ef05fadf',
    '2023-11-21':'f5e5f5fb34b40c69547c57cdd4d100c27a031ca07337cc8742c27fcca881d423',
}


def kdefs(cache):
    count=[]
    for r,tab,lo,hi in bars(cache,{'perp'}):
        check((tab.open_time.to_numpy()==np.arange(lo,hi,MIN)).all(),'perp grid')
        count.extend(tab['count'].to_numpy().reshape(-1,1440))
    return np.stack(count)


def registry(k,bad):
    df=pd.read_csv(HERE/'tape.csv')
    ix=(pd.to_datetime(df.date).astype('int64').values//10**6-START)//DAY
    table=k[ix]
    check(np.array_equal(START+DAY*ix,np.array([utc(s) for s in df.date])),'daily indices')
    df['minute_records']=table.sum(1)
    df['nonempty']=np.count_nonzero(table,axis=1)
    df['difference']=df.records-df.minute_records
    df['checked_minutes']=df.seconds//60
    check((df.seconds%60==0).all(),'incomplete minute')
    problem=bad.assign(date=pd.to_datetime(bad['at'],unit='ms').dt.strftime('%Y-%m-%d'))
    empty=problem[problem.trade_count.eq(0)&problem.kline_count.gt(0)]
    for name,cases in [('problem_minutes',problem),('no_trade_rows',empty)]:
        df[name]=df.date.map(cases.date.value_counts()).fillna(0).astype(int)
        check(df[name].sum()==len(cases),'day membership')
    return df[['date','records','minute_records','difference','nonempty','checked_minutes',
               'problem_minutes','no_trade_rows','selected','jumps','jumps_overlapping','sha256']]


def daily_coverage(cache,item):
    day,url,expected,slots=item
    obtain(cache,('raw',day,url,expected))
    lo=utc(day)
    with ZipFile(cache/('raw-'+day+'.zip')) as z,z.open(z.namelist()[0]) as f:
        columns=f.readline().split(b',')
        check(columns[0]==b'id','original header')
        df=pd.read_csv(f,header=None,usecols=[0,4],dtype='int64')
    times=df.iloc[:,1].values
    check(np.all(np.diff(df.iloc[:,0])>0) and np.all(np.diff(times)>=0)
          and times[0]>=lo and times[-1]<lo+DAY,'daily order')
    # Head and tail intervals are censored at midnight. Include internal gaps >=60 seconds.
    stamps=np.r_[lo,times,lo+DAY]
    intervals=[]
    for i in np.flatnonzero(np.diff(stamps)>=MIN):
        label='head' if i==0 else ('tail' if i==len(times) else 'middle')
        intervals.append((day,label,int(stamps[i]),int(stamps[i+1]),int(stamps[i+1]-stamps[i])))
    return (day,len(times),int(times[0]),int(times[-1])),intervals


def aggregate(cache,item):
    day=item[0]
    url=HOST+'daily/aggTrades/BTCUSDT/BTCUSDT-aggTrades-'+day+'.zip'
    if day in FOCUS:
        expected=FOCUS[day]
    else:
        expected=fetch(url+'.CHECKSUM').decode().split()[0]
    row=obtain(cache,('agg',day,url,expected))
    with ZipFile(cache/('agg-'+day+'.zip')) as z,z.open(z.namelist()[0]) as f:
        cols=['agg_trade_id','price','first_trade_id','last_trade_id','transact_time']
        df=pd.read_csv(f,usecols=cols,float_precision='round_trip')
    t=df.transact_time.to_numpy('int64')
    cents=ticks(df[['price']],100).ravel()
    check((cents>0).all() and (df.first_trade_id<=df.last_trade_id).all(),'aggregate fields')
    check(np.all(np.diff(t)>=0) and np.all(np.diff(df.agg_trade_id)>0) and
          t[0]>=utc(day) and t[-1]<utc(day)+DAY,'aggregate timeline')
    stat=dict(date=day,url=url,sha256=row[3],bytes=row[5],rows=len(df),first=int(t[0]),last=int(t[-1]),
              minutes=len(np.unique(t//MIN)),longest_ms=int(np.diff(t).max()))
    return stat,t,cents


def ten_seconds(t,px,goal):
    i=int(np.searchsorted(t,goal))
    if i<len(t) and t[i]<goal+10000:
        return int(t[i]),int(px[i])
    return 0,0


def compare_day(cache,parts,item,minutes,qs):
    day=item[0]
    stat,t,px=aggregate(cache,item)
    a,_=read_month(parts/(day+'.npz'),item)
    slots=utc(day)+1000*seconds(item[3])
    compare=[]
    for r in minutes.itertuples(index=False,name=None):
        ms,bar=r
        i,j=np.searchsorted(t,[ms,ms+MIN])
        k=int(np.searchsorted(slots,ms))
        check(slots[k]==ms and slots[k+59]==ms+59000,'affected minute')
        cm=int(a[k:k+60,7].sum())
        compare.append((day,ms,cm,int(j-i),int(px[i]) if j>i else 0,bar))
    detail=[]
    for r in qs.itertuples(index=False):
        start=r.t+1000*r.lag
        end=start+30*MIN
        check(utc(day)<=start<=end+10000<=utc(day)+DAY,'cross-day hole')
        tm,u=ten_seconds(t,px,start)
        te,v=ten_seconds(t,px,end)
        got=int(np.sign(v-u)) if u*v>0 else 0
        detail.append((day,r.t,r.lag,tm,u,te,v,got,r.entry,r.end,r.alt_entry,r.alt_end,r.bar_entry,r.bar_end))
    stat.update(disputed_minutes=len(compare),disputed_observed=sum(r[3]>0 for r in compare),
                pairs=len(detail),complete=sum(r[4]>0 and r[6]>0 for r in detail))
    check(stat['disputed_observed']==len(compare) and stat['complete']==len(detail),
          'aggregate date incomplete, requires monthly aggregate cross-check')
    return stat,compare,detail


def run(cache,public,parts,out):
    require_files('REGISTRY_NOTE','MARKET','RECEIPTS','GAPS')
    out.mkdir()
    public.mkdir(parents=True,exist_ok=True)
    bad=pd.read_csv(HERE/'market/mismatches.csv')
    inventory=registry(kdefs(cache),bad)
    csv(inventory,out/'register.csv')
    points=pd.read_csv(HERE/'gaps/results/points.csv')
    absent=points[(points.valid==0)&points.lag.isin([180,360])]
    missing=bad[(bad.trade_count==0)&(bad.kline_count>0)]
    data={i[0]:i for i in records()}
    rows=[]
    gaps=[]
    checks=[]
    cases=[]
    refs=[]
    for row in inventory[inventory.no_trade_rows>0].itertuples():
        day=row.date
        item=data[day]
        record,events=daily_coverage(public,item)
        check(record[1]==row.records,'inconsistent UTC day')
        rows.append(record)
        gaps.extend(events)
        ix=missing['at']//DAY==utc(day)//DAY
        observed=missing.loc[ix,['at','kline_open']]
        paired=absent[(absent.t//DAY)==(utc(day)//DAY)]
        stat,compare,detail=compare_day(public,parts,item,observed,paired)
        checks.append(stat)
        cases.extend(compare)
        refs.extend(detail)
    check(len(cases)==len(missing) and len(refs)==len(absent),'coverage of absent prices')
    csv(pd.DataFrame(rows,columns=['date','rows','first','last']),out/'limits.csv')
    csv(pd.DataFrame(gaps,columns=['date','kind','start','stop','ms']),out/'interruptions.csv')
    csv(pd.DataFrame(cases,columns=['date','minute','monthly_rows','aggregate_rows',
                                   'aggregate_first','official_open']),out/'minutes.csv')
    csv(pd.DataFrame(checks),out/'aggregate.csv')
    report=pd.DataFrame(refs,columns=['date','t','lag','entry_ms','entry','end_ms','end','outcome',
                                     'day_entry','day_end','month_entry','month_end','bar_entry','bar_end'])
    csv(report,out/'missing.csv')
    s=dict(days=len(inventory),day_difference=int(inventory.difference.ne(0).sum()),
           days_shorter=int(inventory.difference.lt(0).sum()),days_longer=int(inventory.difference.gt(0).sum()),
           check_minutes=int(inventory.checked_minutes.sum()),disputed_days=int(inventory.problem_minutes.gt(0).sum()),
           agreed_day_but_disputed_minute=int((inventory.difference.eq(0)&inventory.problem_minutes.gt(0)).sum()),
           minutes_without_prints=len(cases),aggregate_has_rows=sum(r[3]>0 for r in cases),
           aggregated_first_equals_minute_open=sum(r[4]==r[5] for r in cases),
           quote_pairs=len(report),both_endpoints_match=int(((report.entry==report.bar_entry)&
                                                             (report.end==report.bar_end)).sum()))
    dump(s,out/'checks.json')
    print(s)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
