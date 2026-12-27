"""A second reading of every test trade ZIP. No C++ decoder, training or scoring imports."""
from concurrent.futures import ProcessPoolExecutor,as_completed
import csv
from datetime import datetime, timezone
from decimal import Decimal
import gzip
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import numpy as np

DIR=Path(__file__).resolve().parent
BASE='https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/'
REPORT=['date','zip_sha256','bytes','total_records','selected_records','jump_pairs_day',
        'backward_time','selected_seconds','array_sha256']


def keys():
    with gzip.open(DIR/'locked/core.csv.gz','rt') as f:
        stamps=[int(r['t']) for r in csv.DictReader(f)]
    with gzip.open(DIR/'locked/new.csv.gz','rt') as f:
        for r in csv.DictReader(f):
            if any(r[k]=='1' for k in r if k.endswith('_act')):
                stamps.append(int(r['t']))
    if len(set(stamps))!=len(stamps):
        raise ValueError('overlapping schedule keys')
    plan={}
    for ms in stamps:
        for j in range(37):
            s=ms//1000+j*60
            d=datetime.fromtimestamp(s,timezone.utc).date().isoformat()
            plan.setdefault(d,set()).add((s%86400)//60)
    return plan


def fetch(url):
    if not url.startswith(BASE) or '..' in url:
        raise ValueError('origin')
    return subprocess.check_output(['curl','-fsSL','--retry','4','--retry-delay','2',
                                    '--max-time','200','--proto','=https',url])


def decode(member,seconds,mid):
    # Archive order is increasing by ID. A timestamp reversal stops this independent pass.
    buf=[[0]*14 for _ in range(86400)]
    index=last=total=jumps=in_window=0
    has=bytearray(86400)
    for j in seconds:
        has[j]=1
    for raw in member:
        if not total and raw.startswith(b'id,'):
            continue
        oid,price,amount,_,timestamp,side=raw.split(b',')
        num=int(oid)
        ms=int(timestamp)
        ts=(ms-mid)//1000
        if ms<last or num<=index or not 0<=ts<86400:
            raise ValueError('timeline changed')
        gap=int(total>0 and num-index>1)
        jumps+=gap
        index=num
        last=ms
        total+=1
        if not has[ts]:
            continue
        in_window+=1
        px=int(Decimal(price.decode())*100)
        sz=int(Decimal(amount.decode())*1000)
        maker=side.strip().lower()
        if maker not in (b'true',b'false',b'1',b'0'):
            raise ValueError('maker')
        sell=maker in (b'true',b'1')
        r=buf[ts]
        if r[7]==0:
            r[:4]=[ms,px,px,px]
        r[2]=max(px,r[2])
        r[3]=min(px,r[3])
        r[4]=px
        r[5+sell]+=sz
        r[7]+=1
        r[8]+=int(not sell)
        off=11 if sell else 9
        if not r[off]:
            r[off:off+2]=[ms,px]
        r[13]+=gap
    values=np.asarray([buf[s] for s in seconds],dtype='<i8')
    return total,in_window,jumps,0,len(values),sha256(values.tobytes()).hexdigest()


def one(folder,day,minutes,expected):
    output=folder/(day+'.csv')
    if output.exists():
        with output.open() as f:
            row=next(csv.DictReader(f))
        if row!=expected:
            raise ValueError(('cache',day))
        return row
    basename='BTCUSDT-trades-'+day+'.zip'
    proof=fetch(BASE+basename+'.CHECKSUM').decode().split()
    if proof[0]!=expected['zip_sha256'] or proof[1].lstrip('*')!=basename:
        raise ValueError(('revision',day))
    data=fetch(BASE+basename)
    if sha256(data).hexdigest()!=proof[0]:
        raise ValueError(('hash',day))
    seconds=[s for m in sorted(minutes) for s in range(m*60,(m+1)*60)]
    mid=int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())*1000
    with ZipFile(BytesIO(data)) as z:
        with z.open(basename[:-4]+'.csv') as member:
            stats=decode(member,seconds,mid)
    row=dict(zip(REPORT,map(str,[day,proof[0],len(data),*stats]),strict=True))
    if row!=expected:
        raise ValueError((day,[k for k in REPORT if row[k]!=expected[k]]))
    with output.open('x',newline='') as f:
        w=csv.DictWriter(f,fieldnames=REPORT,lineterminator='\n')
        w.writeheader()
        w.writerow(row)
    return row


def main(folder,output):
    if not __debug__:
        raise ValueError('use normal Python mode')
    folder.mkdir(exist_ok=True,parents=True)
    with (DIR/'rollup.csv').open() as f:
        records={r['date']:{k:r[k] for k in REPORT} for r in csv.DictReader(f)}
    plan=keys()
    if set(records)!=set(plan):
        raise ValueError('days')
    matches={}
    jobs=int(os.environ.get('NEAR_JOBS','3'))
    if jobs not in range(1,5):
        raise ValueError('1 to 4 workers')
    with ProcessPoolExecutor(jobs) as pool:
        todo={pool.submit(one,folder,d,plan[d],records[d]):d for d in sorted(plan)}
        for n,future in enumerate(as_completed(todo),1):
            try:
                matches[todo[future]]=future.result()
            except Exception:
                for other in todo:
                    other.cancel()
                raise
            if n%10==0 or n==len(plan):
                print('re-read',n,'of',len(plan),flush=True)
    with output.open('x',newline='') as f:
        w=csv.DictWriter(f,fieldnames=REPORT,lineterminator='\n')
        w.writeheader()
        w.writerows(matches[k] for k in sorted(matches))


if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))
