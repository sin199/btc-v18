"""Second source reader. Does not import or call the index decoder."""
import calendar
import csv
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from io import TextIOWrapper
import json
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np

from .base import check, digest, dump, verify, previous, OLD


def run(zips,vector,proofs,work,dest):
    verify("DESIGN")
    truth=np.load(vector,allow_pickle=False,mmap_mode="r")
    first=int(datetime(2021,12,1,tzinfo=timezone.utc).timestamp()*1000)
    answers=np.zeros(2_629_440,dtype='<i8')
    check(len(truth)==len(answers),"5 years")
    with (proofs/"months.csv").open() as f:
        manifest=list(csv.DictReader(f))
    expected=[f"{y:04d}-{m:02d}" for y in range(2021,2027) for m in range(1,13)
              if (2021,12)<=(y,m)<(2026,12)]
    check([r["month"] for r in manifest]==expected,"month order")
    n=0
    summary=dict(rows=0,absent=0,invalid=0,below60=0,bytes=0)
    for ref in manifest:
        y,m=map(int,ref["month"].split("-"))
        start=int(datetime(y,m,1,tzinfo=timezone.utc).timestamp()*1000)
        minutes=calendar.monthrange(y,m)[1]*1440
        name=f"BTCUSDT-1m-{y}-{m:02d}.zip"
        path=zips/name
        h,label=path.with_suffix(".zip.CHECKSUM").read_text().split()
        check(label.lstrip("*")==name and h==ref["sha256"]==sha256(path.read_bytes()).hexdigest(),name)
        check(ref["url"]=="https://data.binance.vision/data/futures/um/monthly/indexPriceKlines/BTCUSDT/1m/"+name,
              "archive type")
        rows=bad=low=0
        prev=start-1
        with ZipFile(path) as archive:
            check(len(archive.namelist())==1,"single table")
            with archive.open(archive.namelist()[0]) as member:
                for rr in csv.reader(TextIOWrapper(member,encoding="utf8")):
                    if rr[0]=="open_time" and not rows:
                        continue
                    t=int(rr[0])
                    check(prev<t<start+minutes*60000 and t%60000==0 and len(rr)==12,"time order")
                    prev=t
                    rows+=1
                    low+=int(rr[8])<60
                    valid=int(rr[8])>0 and int(rr[6])==t+59999
                    value=Decimal(rr[4])*100000000
                    check(value>0 and int(value)==value,"index precision")
                    if valid:
                        answers[(t-first)//60000]=int(value)
                    else:
                        bad+=1
        for k,v in dict(rows=rows,absent=minutes-rows,invalid=bad,below60=low,bytes=path.stat().st_size).items():
            check(int(ref[k])==v,"raw "+k)
            summary[k]+=v
        n+=1
    check(np.array_equal(truth,answers),"index vector")
    facts=json.loads((proofs/"facts.json").read_text())
    check(all(facts[k]==v for k,v in summary.items()) and facts["close_1e8"]==digest(vector),"facts")
    records=["locked/"+p.name for p in (OLD/"locked").iterdir() if p.is_file()]
    records+=["checks/verified-lock.json","checks/prefix.json"]
    previous(*records)
    for name in records:
        if name.startswith("locked/"):
            f=work/"upstream"/Path(name).name
        else:
            f=work/("upstream-audit.json" if name.endswith("lock.json") else "upstream-prefix.json")
        check(f.read_bytes()==(OLD/name).read_bytes(),"regenerated "+name)
    result=dict(validated_months=n,index_minutes=len(answers),positive=int((answers>0).sum()),
                raw_rows=summary["rows"],official_bytes=summary["bytes"],differences=0,
                upstream={k:digest(OLD/k) for k in records})
    dump(result,dest)
    print(n,"original archives verified",len(answers),"grid minutes",len(records),"upstream checks")


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
