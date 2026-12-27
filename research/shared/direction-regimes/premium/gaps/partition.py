"""Separately audit interleaved archives without amending the strict reader or any forecast."""
from collections import defaultdict
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np

from .month import anomalies, archive, download, extract, read_month
from ..files import check, utc, require_files
from ..tape import records, seconds, key, program_ok, decimal_decode, run_decoder

FIELDS=['month_rows','day_rows','month_jumps','month_bad','month_reverse_ms','month_id_nonincrease',
        'first_from_id','first_to_id','first_from_ms','first_to_ms','day_bad','day_reverse_ms',
        'day_id_nonincrease','jumps']


def partition(file,parser,program,item,url,sha,size):
    day,_,_,slots=item
    data,counters=extract(file,parser,day)
    check(file.read(1)==b'','incomplete monthly member')
    meta=dict(zip(FIELDS,counters,strict=True))
    x,counts=run_decoder(data,program,'perp',day,slots)
    rows,selected,jumps,local,reverse=counts
    data.seek(0)
    confirm=decimal_decode(data,seconds(slots).tolist(),utc(day))
    h=sha256(x.tobytes()).hexdigest()
    check(meta['day_rows']==rows and meta['jumps']==jumps,'partition record count')
    check(confirm==(rows,selected,jumps,0,len(x),h) and reverse==0,'two reads')
    meta.update(date=day,url=url,sha256=sha,bytes=size,selected=selected,
                jumps_overlapping=local,seconds=len(x),schedule=key(item),seconds_sha=h,
                decimal_sha=confirm[-1],reordered=int(meta['day_bad']>0))
    return x,meta


def run(parser,program,cache,days):
    require_files('ORDER_NOTE','MONTH_CODE','GAP_PLAN','TAPE')
    program_ok()
    if not days:
        require_files('MARKET')
        days=anomalies()
    items={a[0]:a for a in records()}
    missing=defaultdict(list)
    cache.mkdir(parents=True,exist_ok=True)
    for day in sorted(set(days)):
        check(day in items and date.fromisoformat(day).isoformat()==day,'unknown date')
        path=cache/(day+'.npz')
        if path.exists():
            _,n=read_month(path,items[day])
            check(all(k in n for k in FIELDS),'wrong cache format')
            print(day,'cached',n['day_rows'],flush=True)
        else:
            missing[day[:7]].append(day)
    for month,dates in missing.items():
        u,h=archive(month)
        print(month,h,flush=True)
        with download(u,h) as blob,ZipFile(blob) as z:
            size=blob.getbuffer().nbytes
            name=u.split('/')[-1][:-4]+'.csv'
            check(z.namelist()==[name],'member')
            for day in dates:
                path=cache/(day+'.npz')
                with z.open(name) as f:
                    x,n=partition(f,parser,program,items[day],u,h,size)
                temp=path.with_suffix('.part')
                with temp.open('wb') as output:
                    np.savez_compressed(output,x=x,info=json.dumps(n,sort_keys=True))
                read_month(temp,items[day])
                temp.replace(path)
                print(day,n['month_bad'],n['day_bad'],n['day_rows'],n['selected'],flush=True)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:4]),sys.argv[4:])
