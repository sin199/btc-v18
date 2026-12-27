"""Verify ZIP identity, extract a complete UTC day and run both registered decoders."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd

from ..files import check, HOST, utc, require_files, HERE, MONTHS
from ..tape import records, seconds, key, program_ok, decimal_decode, run_decoder
from near.archive import fetch


def archive(month):
    check(month in MONTHS,'research only')
    url=HOST+'monthly/trades/BTCUSDT/BTCUSDT-trades-'+month+'.zip'
    h,name=fetch(url+'.CHECKSUM').decode().split()
    check(name.lstrip('*')==url.rsplit('/',1)[1] and len(h)==64,'month signature')
    return url,h


def download(url,expected):
    # Keep only one compressed archive in memory. Resume a short transfer at the verified
    # byte count and reject any server-side range error by checking the complete digest.
    check(url.startswith(HOST+'monthly/trades/BTCUSDT/') and '..' not in url,'public URL')
    data=BytesIO()
    digest=sha256()
    for _ in range(4):
        cmd=['curl','-fsSL','--max-time','600','--proto','=https']
        if data.tell():
            cmd.extend(['--range',str(data.tell())+'-'])
        with subprocess.Popen(cmd+[url],stdout=subprocess.PIPE) as proc:
            with proc.stdout:
                for block in iter(lambda:proc.stdout.read(1<<20),b''):
                    data.write(block)
                    digest.update(block)
                    check(data.tell()<3_000_000_000,'unexpected archive size')
            status=proc.wait()
        if digest.hexdigest()==expected and not status:
            data.seek(0)
            return data
        if not status:  # full but a gateway may have returned a partial range
            check(data.tell()>0,'empty response')
    raise RuntimeError(('bad month SHA-256 or short transfer',url,data.tell()))


def extract(file,program,day):
    begin=utc(day[:7]+'-01')
    end=begin+pd.Period(day[:7]).days_in_month*86_400_000
    args=[str(program.resolve()),str(begin),str(end),str(utc(day))]
    buf=BytesIO()
    with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        with ThreadPoolExecutor(1) as pool, p.stdout, p.stderr:
            rec=pool.submit(shutil.copyfileobj,p.stdout,buf,1<<20)
            try:
                with p.stdin:
                    shutil.copyfileobj(file,p.stdin,1<<20)
            except BrokenPipeError:
                pass
            status=p.wait()
            err=p.stderr.read()
            check(status==0,(day,err[:160]))
            rec.result()
    buf.seek(0)
    return buf,list(map(int,err.split()))


def decode(file,parser,program,item,url,sha,size):
    day,_,_,slots=item
    raw,summary=extract(file,parser,day)
    scanned,kept,skips=summary
    check(file.read(1)==b'','unread ZIP bytes')
    x,counts=run_decoder(raw,program,'perp',day,slots)
    rows,selected,jumps,local,reverse=counts
    raw.seek(0)
    confirm=decimal_decode(raw,seconds(slots).tolist(),utc(day))
    h=sha256(x.tobytes()).hexdigest()
    check(kept==rows and confirm==(rows,selected,jumps,0,len(x),h) and reverse==0,'month decoder')
    note=dict(date=day,url=url,sha256=sha,bytes=size,month_rows=scanned,month_jumps=skips,
              day_rows=rows,selected=selected,jumps=jumps,jumps_overlapping=local,
              seconds=len(x),schedule=key(item),seconds_sha=h,decimal_sha=confirm[-1])
    return x,note


def read_month(path,item):
    with np.load(path,allow_pickle=False) as z:
        x=z['x']
        note=json.loads(str(z['info']))
    n=seconds(item[3])
    check(note['date']==item[0] and note['schedule']==key(item),'cache identity')
    check(x.shape==(len(n),14) and len(n)==note['seconds'] and x.dtype==np.dtype('<i8'),'cache seconds')
    check(np.all((x[:,0]==0)|((x[:,0]-utc(item[0]))//1000==n)),'second alignment')
    check(note['selected']==x[:,7].sum(),'cache records')
    check(note['seconds_sha']==sha256(x.tobytes()).hexdigest()==note['decimal_sha'],'cache digest')
    return x,note


def anomalies():
    table=pd.read_csv(HERE/'market/mismatches.csv')
    return sorted(set(pd.to_datetime(table['at'],unit='ms').dt.strftime('%Y-%m-%d')))


def run(parser,program,cache,days):
    require_files('GAP_PLAN','TAPE')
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
            print(day,'cache',n['day_rows'],flush=True)
        else:
            missing[day[:7]].append(day)
    for month,dates in missing.items():
        u,h=archive(month)
        print(month,h,flush=True)
        with download(u,h) as blob,ZipFile(blob) as z:
            size=blob.getbuffer().nbytes
            name=u.split('/')[-1][:-4]+'.csv'
            check(z.namelist()==[name],'month ZIP member')
            for day in dates:
                path=cache/(day+'.npz')
                with z.open(name) as file:
                    x,info=decode(file,parser,program,items[day],u,h,size)
                temp=path.with_suffix('.part')
                with temp.open('wb') as f:
                    np.savez_compressed(f,x=x,info=json.dumps(info,sort_keys=True))
                read_month(temp,items[day])
                temp.replace(path)
                print(day,'ok',info['day_rows'],info['selected'],flush=True)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:4]),sys.argv[4:])
