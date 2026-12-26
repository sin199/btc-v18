"""Reparse the two public derivative series from ZIP rows, without model or grid builder imports."""
from collections import Counter
import csv
from datetime import datetime, timezone
from hashlib import sha256
from io import TextIOWrapper
import json
from math import isfinite
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np

ROOT=Path(__file__).resolve().parent
UTC=timezone.utc
START=int(datetime(2021,11,1,tzinfo=UTC).timestamp())


def num(text):
    try:
        n=float(text)
        return n if isfinite(n) and n>0 else None
    except (TypeError,ValueError):
        return None


def review(cache,grid):
    assert __debug__
    n=(datetime(2026,12,1,tzinfo=UTC)-datetime(2021,11,1,tzinfo=UTC)).days*1440
    prem=np.full(n,np.nan)
    pos=np.full((n//5,2),np.nan)
    seen=set()
    count=Counter()
    with (ROOT/'extras.csv').open() as f:
        records=list(csv.DictReader(f))
    for r in records:
        kind,day=r['kind'],r['date']
        if r['sha256']=='absent':
            count['missing']+=1
            continue
        path=cache/'extra'/f'{kind}-{day}.zip'
        assert sha256(path.read_bytes()).hexdigest()==r['sha256']
        proof=path.with_suffix('.zip.CHECKSUM').read_text().split()
        assert proof[0]==r['sha256'] and proof[1].lstrip('*')==Path(r['url']).name
        count['archives']+=1
        with ZipFile(path) as z,z.open(Path(r['url']).stem+'.csv') as body:
            reader=csv.reader(TextIOWrapper(body,encoding='ascii'))
            if kind=='premium':
                for j,x in enumerate(reader):
                    if not j and not x[0].isdecimal():
                        continue
                    ts=int(x[0])
                    assert ts%60000==0
                    assert datetime.fromtimestamp(ts/1000,UTC).strftime('%Y-%m')==day
                    if int(x[6])==ts+59999 and float(x[3])<=float(x[4])<=float(x[2]):
                        prem[(ts//1000-START)//60]=float(x[4])
                    count['premium_rows']+=1
            else:
                header=next(reader)
                assert header[2]=='sum_open_interest' and header[6]=='count_long_short_ratio'
                for x in reader:
                    count['metrics_rows']+=1
                    stamp=datetime.fromisoformat(x[0]).replace(tzinfo=UTC)
                    if stamp.date().isoformat()!=day or stamp.minute%5 or stamp.second or stamp.microsecond:
                        continue
                    slot=(int(stamp.timestamp())-START)//300
                    pair=(num(x[2]),num(x[6]))
                    if slot in seen or None in pair:
                        pos[slot]=np.nan
                    else:
                        pos[slot]=pair
                    seen.add(slot)
    for name,arr in (('premium',prem),('positions',pos)):
        np.testing.assert_array_equal(arr,np.load(grid/(name+'.npy'),allow_pickle=False))
        count['matched_'+name]=int(np.isfinite(arr.reshape(len(arr),-1)).all(1).sum())
    return count


if __name__=='__main__':
    checks=review(Path(sys.argv[1]),Path(sys.argv[2]))
    with Path(sys.argv[3]).open('x') as f:
        print(json.dumps(checks,sort_keys=True,indent=2),file=f)
    print(checks)
