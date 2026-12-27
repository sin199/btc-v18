"""Pin daily public trade files after the joint decision lock."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
import re
import sys
import pandas as pd

from .files import HERE,PARENT,HOST,require_files,check,csv,jobs
from near.archive import fetch
from near.tape import schedule


def clocks():
    require_files('LOCK')
    f=pd.read_csv(HERE/'locked/selected.csv')
    check(f.t.is_unique and f.t.is_monotonic_increasing,'selected times')
    return f,schedule(f.t)


def url(day):
    d=date.fromisoformat(day).isoformat()
    check(d==day and '2021-12-01'<=d<'2026-12-01',d)
    return HOST+'daily/trades/BTCUSDT/BTCUSDT-trades-'+d+'.zip'


def proof(folder,day):
    name=url(day)
    path=folder/(day+'.CHECKSUM')
    if not path.exists():
        data=fetch(name+'.CHECKSUM')
        temp=path.with_suffix('.part')
        temp.write_bytes(data)
        temp.replace(path)
    h,k=path.read_text().split()
    check(k.lstrip('*')==name.split('/')[-1] and re.fullmatch(r'[a-f0-9]{64}',h),day)
    return day,name,h


def prior_days():
    old={}
    for rel in ['near/price/trades.csv','near/trades.csv','spot/prints/rollup.csv','spot/transfer/rollup.csv']:
        f=pd.read_csv(PARENT/rel)
        for row in f[f.kind=='perp'].to_dict('records'):
            h=row.get('sha256',row.get('zip_sha256'))
            check(old.setdefault(row['date'],h)==h,'parent digest conflict')
    return old


def pin(cache,target):
    _,plan=clocks()
    cache.mkdir(exist_ok=True,parents=True)
    prev=prior_days()
    def one(day):
        d,u,h=proof(cache,day)
        check(prev.get(d,h)==h,('changed source',day))
        ns=sum(b-a for _,a,b,_ in plan[d])
        return d,u,h,int(d in prev),ns
    rows=[]
    with ThreadPoolExecutor(jobs()) as pool:
        for r in pool.map(one,plan):
            rows.append(r)
            if len(rows)%100==0 or len(rows)==len(plan):
                print(len(rows),'of',len(plan),flush=True)
    f=pd.DataFrame(rows,columns=['date','url','sha256','earlier_digest','seconds'])
    csv(f,target)
    print('previous digests',int(f.earlier_digest.sum()),'seconds',f.seconds.sum())


def records():
    require_files('DATES')
    _,plan=clocks()
    f=pd.read_csv(HERE/'days.csv')
    check(f.date.tolist()==list(plan),'archive dates')
    for row in f.itertuples():
        slots=plan[row.date]
        check(row.url==url(row.date) and row.seconds==sum(b-a for _,a,b,_ in slots),'manifest')
        yield row.date,row.url,row.sha256,slots


if __name__=='__main__':
    pin(*map(Path,sys.argv[1:]))
