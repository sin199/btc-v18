"""Separate as-archived sensitivity. Do not change any primary input."""
from concurrent.futures import ThreadPoolExecutor
import csv
from decimal import Decimal
from io import TextIOWrapper
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd
from .base import START,M,DAY,HERE,check,verify,dump,save,digest
from .index import read,URL
from onset_clock.source import raw


def obtain(path,url):
    if not path.exists():
        partial=path.with_suffix(path.suffix+".part")
        res=subprocess.run(["curl","-sSL","--max-time","50","--retry","3","--retry-delay","1",
                            "-w","%{http_code}","-o",str(partial),url],capture_output=True,check=True)
        if res.stdout==b"404":
            partial.unlink(missing_ok=True)
            return False
        check(res.stdout==b"200",f"{url}: HTTP "+str(res.stdout))
        partial.replace(path)
    return True


def parse(path,day):
    floor=START+day*DAY
    rows=raw(path)
    index=rows[0].to_numpy(np.int64)
    check(np.all(np.diff(index)>0) and np.all(index%M==0) and index.min()>=floor and
          index.max()<floor+DAY,"daily order")
    ok=(rows[6].to_numpy()==index+M-1)&(rows[8].to_numpy()>0)&(rows[4].to_numpy()>0)
    result=np.zeros(1440,dtype='<i8')
    result[(index[ok]-floor)//M]=np.rint(rows[4].to_numpy()[ok]*1e8).astype(np.int64)
    rebuilt=[0]*1440
    with ZipFile(path) as z:
        check(len(z.namelist())==1,"unexpected daily zip")
        with z.open(z.namelist()[0]) as member:
            for r in csv.reader(TextIOWrapper(member,encoding="utf8")):
                if r[0]=="open_time":
                    continue
                n,k=int(r[0]),Decimal(r[4])*100000000
                if int(r[6])==n+59999 and int(r[8])>0 and k>0:
                    check(k==int(k),"precision")
                    rebuilt[(n-floor)//M]=int(k)
    check(result.tolist()==rebuilt,"independent daily prices")
    return result


def inspect(cache,base,day):
    date=pd.Timestamp(START+day*DAY,unit="ms").date().isoformat()
    name=f"BTCUSDT-1m-{date}.zip"
    url=URL.replace("/monthly/","/daily/")+name
    p=cache/name
    manifest=cache/(name+".CHECKSUM")
    old=base[1440*day:1440*(day+1)]
    row=dict(day=date,url=url,sha256="",bytes=0,missing=int((old==0).sum()),valid=0,
             overlap=0,mismatch=0,added=0,status="not_found")
    if not obtain(manifest,url+".CHECKSUM") or not obtain(p,url):
        return row,old.copy()
    sha,label=manifest.read_text().split()
    check(sha==digest(p) and label.lstrip("*")==name,"daily hash")
    new=parse(p,day)
    agree=(old>0)&(new>0)
    disagreement=int((old[agree]!=new[agree]).sum())
    fill=(old==0)&(new>0)&(disagreement==0)
    row.update(sha256=sha,bytes=p.stat().st_size,valid=int((new>0).sum()),
               overlap=int(agree.sum()),mismatch=disagreement,added=int(fill.sum()),
               status="conflict" if disagreement else "match" if agree.any() else "no_overlap")
    return row,np.where(fill,new,old)


def run(primary,cache,target,report):
    verify("DESIGN","INPUT","GAPS_DESIGN")
    x=read(primary,HERE/"index-source")
    days=np.unique(np.flatnonzero(x==0)//1440).tolist()
    check(len(days)==16 and not target.exists() and not report.exists(),"gap calendar or destination")
    cache.mkdir(exist_ok=True,parents=True)
    with ThreadPoolExecutor(3) as pool:
        pairs=list(pool.map(lambda d:inspect(cache,x,d),days))
    y=x.copy()
    for i,(_,grid) in zip(days,pairs,strict=True):
        y[1440*i:1440*(i+1)]=grid
    r=pd.DataFrame([row for row,_ in pairs])
    check((y[x>0]==x[x>0]).all() and (y!=x).sum()==r.added.sum(),"non-destructive merge")
    with target.open("xb") as f:
        np.save(f,y,allow_pickle=False)
    report.mkdir()
    save(r,report/"daily.csv")
    facts=dict(days=len(days),missing=int((x==0).sum()),added=int((x!=y).sum()),
               remaining=int((y==0).sum()),overlap=int(r.overlap.sum()),mismatches=int(r.mismatch.sum()),
               no_overlap=int(r.status.eq("no_overlap").sum()),no_file=int(r.status.eq("not_found").sum()),
               close_1e8=digest(target))
    dump(facts,report/"facts.json")
    print(facts)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
