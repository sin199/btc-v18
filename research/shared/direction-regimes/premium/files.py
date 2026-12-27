"""Read-only market sources. Re-use only pinned archives, never impute a missing quote."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile
import json
import os
import re
import sys
import numpy as np
import pandas as pd

from near.archive import check, fingerprint, pinned, obtain, fetch, HOST
from near.inputs import utc, csv, MIN, DAY, ticks

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
START = utc('2021-07-01')
BEGIN = utc('2021-08-01')
END = utc('2026-12-01')
MONTHS = pd.period_range('2021-07','2026-11',freq='M').astype(str).tolist()
EDGES = [utc(str(x.date())) for x in pd.date_range('2021-12-01','2026-12-01',freq='6MS')]
WINDOWS = {'early':(EDGES[0],EDGES[4]), 'primary':(EDGES[4],EDGES[9]),
           'recent':(EDGES[9],EDGES[10])}
LAGS = (180, 210, 360, 390)
HEADER = 'open_time open high low close volume close_time quote_volume count taker_buy_volume taker_buy_quote_volume ignore'.split()


def dump(obj, path):
    with path.open('x') as out:
        json.dump(obj, out, indent=2, sort_keys=True, allow_nan=False)
        out.write('\n')


def require_files(*stems):
    for stem in stems:
        for line in (HERE/(stem+'.sha256')).read_text().splitlines():
            code, file = line.split()
            check(fingerprint(HERE/file)==code, file)


def jobs():
    n=int(os.environ.get('RG14_JOBS','3'))
    check(1<=n<=4,'worker count')
    return n


def legacy():
    m=pd.read_csv(pinned('sources.csv'))
    m=m[m.month.isin(MONTHS)&m.tag.isin(['perp','fee','mark'])]
    check(len(m)==3*len(MONTHS) and not m.duplicated(['tag','month']).any(),'manifest')
    return m


def premium_url(month):
    check(month in MONTHS, 'research months only')
    return HOST+'monthly/premiumIndexKlines/BTCUSDT/1m/BTCUSDT-1m-'+month+'.zip'


def pin(target):
    def one(m):
        url=premium_url(m)
        h, name=fetch(url+'.CHECKSUM').decode().split()
        check(re.fullmatch('[a-f0-9]{64}',h) and name.lstrip('*')==url.split('/')[-1],m)
        return ['premium',m,url,h]
    with ThreadPoolExecutor(jobs()) as pool:
        records=list(pool.map(one,MONTHS))
    csv(pd.DataFrame(records,columns=['tag','month','url','sha256']),target)
    print('Public premium digests',len(records))


def manifest():
    m=pd.read_csv(HERE/'premium.csv')
    check(m.month.tolist()==MONTHS and m.tag.eq('premium').all(),'premium months')
    check(m.url.tolist()==[premium_url(v) for v in MONTHS],'origin')
    return pd.concat([legacy()[m.columns],m],ignore_index=True)


def download(cache):
    require_files('PLAN','SOURCE')
    cache.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(jobs()) as pool:
        out=list(pool.map(lambda r:obtain(cache,r),manifest().itertuples(index=False,name=None)))
    print('Archives',len(out))


def read(path,kind):
    fields=HEADER if kind!='fee' else ['calc_time','funding_interval_hours','last_funding_rate']
    with ZipFile(path) as z:
        check(len(z.infolist())==1,'archive members')
        with z.open(z.namelist()[0]) as f:
            header=f.readline().decode().strip().split(',')
        has_header=not header[0].isdigit()
        check(len(header)==len(fields) and (not has_header or header[0]==fields[0]),'unexpected header')
        with z.open(z.namelist()[0]) as f:
            return pd.read_csv(f,skiprows=int(has_header),header=None,names=fields,float_precision='round_trip')


def bars(cache, kinds):
    for r in manifest().itertuples():
        if r.tag not in kinds:
            continue
        name=cache/f'{r.tag}-{r.month}.zip'
        check(fingerprint(name)==r.sha256,'Archive digest '+name.name)
        f=read(name,r.tag)
        lo=utc(r.month+'-01')
        hi=lo+pd.Period(r.month).days_in_month*DAY
        ix=f.iloc[:,0].to_numpy('int64')
        check((np.diff(ix)>0).all() and ix[0]>=lo and ix[-1]<hi, name.name)
        if r.tag!='fee':
            check((ix%MIN==0).all() and (f.close_time==ix+MIN-1).all(),name.name)
            check(f.high.ge(f[['open','low','close']].max(axis=1)).all()
                  and f.low.le(f[['open','high','close']].min(axis=1)).all(),name.name)
        yield r, f, lo, hi


def dense(cache):
    n=(END-START)//MIN
    price=np.zeros((n,7),dtype=np.int64)
    prem=np.full(n,np.nan)
    rows=[]
    for r,f,lo,hi in bars(cache,['perp','premium']):
        i=(f.open_time.to_numpy()-START)//MIN
        missing=(hi-lo)//MIN-len(f)
        count=f['count'].to_numpy('int64')
        check((count>=0).all(),r.month)
        if r.tag=='perp':
            a=ticks(f[['open','high','low','close']],100)
            v=ticks(f[['volume','taker_buy_volume']],1000)
            check(not missing and (a>0).all() and (v>=0).all() and (v[:,1]<=v[:,0]).all(),r.month)
            check(np.array_equal(v[:,0]>0,count>0),'trades and volume')
            price[i]=np.column_stack((a,v,count))
        else:
            valid=count>0
            p=ticks(f[['close']],10**8).ravel()
            prem[i[valid]]=p[valid]
        rows.append([r.tag,r.month,len(f),missing,int(sum(count==0)),int(count.min()),int(count.max())])
    check((price[:,0]>0).all(),'futures minute grid')
    meta=pd.DataFrame(rows,columns=['tag','month','present','absent','zero_count','min_count','max_count'])
    return price, prem, meta


if __name__=='__main__':
    {'pin':pin,'download':download}[sys.argv[1]](Path(sys.argv[2]))
