"""Confirm the exact empty 10 s interval from the previously pinned public day. No alternate price."""
from pathlib import Path
from zipfile import ZipFile
import json
import sys
import numpy as np
import pandas as pd

from spot.prints.source import digest,download
from spot.source import HERE,require
from spot.transfer.archive import load,LENGTH,clocks,FOLDER

TARGET = 1791933300000
DAY = '2026-10-13'


def run(cache,sample,out):
    x = load(cache,FOLDER/'rollup.csv',LENGTH)
    t = clocks().t.to_numpy()
    failures = []
    for label,extra in [('start',0),('finish',1800)]:
        for d in range(180,361):
            pos = d+extra
            for j in np.flatnonzero(x[:,pos:pos+10,7].sum(1)==0):
                failures.append((int(t[j]),int(d),label,int(t[j]+pos*1000)))
    require(failures==[(TARGET,260,'finish',TARGET+2060000)],failures)
    start = failures[0][-1]
    end = start+10000
    # Redownload and check all raw records. The last trade of a second may differ from its first.
    sample.mkdir(exist_ok=True,parents=True)
    new = digest(sample,('perp',DAY))
    row = pd.read_csv(FOLDER/'sources.csv').set_index('date').loc[DAY]
    require(new[4]==row.sha256 and new[3]==row.url,'revised data')
    path = download(sample,new)
    prev,post,count,total = 0,start+86400000,0,0
    with ZipFile(path) as z,z.open(z.namelist()[0]) as f:
        require(f.readline().startswith(b'id,price,qty,'),'trade schema')
        for event in f:
            ts = int(event.split(b',')[4])
            if ts<start:
                prev = max(prev,ts)
            elif ts>=end:
                post = min(post,ts)
            else:
                count+=1
            total+=1
    require(prev<start<end<=post and count==0 and total==3476395, 'unexpected fill')
    result = dict(alert_ms=TARGET,lag=260,leg='finish',start_inclusive=start,end_exclusive=end,records=count,
                  last_before_ms=prev,next_after_ms=post,archive_records=total,sha256=new[4],
                  missing_windows=len(failures),checked_pairs=len(t)*181)
    with out.open('x') as f:
        json.dump(result,f,indent=2,sort_keys=True)
        f.write('\n')
    print(result)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
