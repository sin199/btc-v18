"""Parse verified daily snapshots. Missing intervals stay empty."""
import csv
from datetime import datetime,timezone
from io import BytesIO,StringIO
from zipfile import ZipFile
from math import isfinite
import sys
from pathlib import Path
import pandas as pd
from archive import dates,pair,name,URL


def number(x):
    try:
        value = float(x)
        if value>0 and isfinite(value):
            return value
    except ValueError:
        pass
    return None


def collect(cache,out):
    sources,points = [],[]
    for day in dates():
        summary = dict(day=day,url=URL+name(day),sha256='',records=0,valid=0,invalid=0,off_grid=0,duplicates=0)
        try:
            body,summary['sha256'] = pair(cache,day)
        except FileNotFoundError:
            sources.append(summary)
            continue
        bucket = {}
        with ZipFile(BytesIO(body)) as z:
            assert len(z.namelist())==1
            for a in csv.DictReader(StringIO(z.read(z.namelist()[0]).decode('utf-8-sig'))):
                assert a['symbol']=='BTCUSDT'
                summary['records']+=1
                dt = datetime.fromisoformat(a['create_time']).replace(tzinfo=timezone.utc)
                stamp = int(dt.timestamp()*1000)
                if stamp%300000 or str(dt.date())!=day:
                    summary['off_grid']+=1
                    continue
                values = number(a['sum_open_interest']),number(a['count_long_short_ratio'])
                bucket.setdefault(stamp,[]).append(values)
        for stamp,items in sorted(bucket.items()):
            summary['duplicates']+=len(items)-1
            if len(set(items))>1 or None in items[0]:
                summary['invalid']+=1
                continue
            summary['valid']+=1
            points.append((stamp,*items[0]))
        sources.append(summary)
    q = pd.DataFrame(points,columns=['t','oi','ratio'])
    assert q.t.is_monotonic_increasing and q.t.is_unique
    out.mkdir(exist_ok=False)
    q.to_csv(out/'metrics.csv.gz',index=False,compression=dict(method='gzip',mtime=0))
    h = pd.DataFrame(sources)
    h.to_csv(out/'sources.csv',index=False)
    print('days',len(h),'missing days',sum(h.sha256==''),'expected',288*len(h),'kept',len(q))
    print(h[['records','invalid','off_grid','duplicates']].sum().to_dict())


if __name__=='__main__':
    collect(Path(sys.argv[1]),Path(sys.argv[2]))
