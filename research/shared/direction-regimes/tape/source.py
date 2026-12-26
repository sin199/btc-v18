"""Map only the pre-existing G clock to Binance daily checksums. No account or API."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREFIX = 'https://data.binance.vision/data/futures/um/daily/aggTrades/BTCUSDT/'
DAY = 86400
WIDTH = 36 * 60
TRAIN_STOP = 1732924800000  # 2024-11-30 UTC
TEST = 1733011200000  # 2024-12-01 UTC
STOP = 1796083200000  # 2026-12-01 UTC
LOCK = '6f1f58e14e88f9873f1fcdc24301c035deea6761d3689ad3c43f400b46d88590'
SELECTION = 'c2d7127f17a23fdac4dcf21fd9743d28391ad712fc87264da2b8d99d68dee613'


def calls():
    f = ROOT/'depth/locked/calls.csv.gz'
    g = ROOT/'delivery/selection.csv'
    assert sha256(f.read_bytes()).hexdigest()==LOCK and sha256(g.read_bytes()).hexdigest()==SELECTION
    a = pd.read_csv(f, usecols=['t','i','G','G_act']).query('G_act==1').drop(columns='G_act')
    b = pd.read_csv(g, usecols=['t','direction','screen']).query('screen==1')
    table = a.merge(b, on='t', how='left', validate='one_to_one').fillna(0).astype('int64')
    assert len(table)==980 and table.screen.sum()==737
    assert (np.sign(table.G)*table.screen==table.direction).all()
    assert np.all(table.t.diff().dropna()>=3_600_000) and (table.t%1_800_000==0).all()
    assert table.t.max()+WIDTH*1000 < STOP
    return table


def segments(times):
    """Daily slices [a,b) in UTC seconds, with signal number and destination offset."""
    by_day = defaultdict(list)
    for j,t in enumerate(times):
        assert t%1000==0
        copied = 0
        while copied<WIDTH:
            pos = int(t)//1000 + copied
            day = datetime.fromtimestamp(pos,timezone.utc).date().isoformat()
            start = pos%DAY
            size = min(WIDTH-copied,DAY-start)
            by_day[day].append((start,start+size,j,copied))
            copied += size
    return dict(by_day)


def fetch(url,timeout=150):
    assert url.startswith(PREFIX) and '..' not in url
    args = ['curl','--silent','--show-error','--location','--max-time',str(timeout),
            '--retry','2','--retry-delay','2','--retry-connrefused','--write-out','%{http_code}',url]
    x = subprocess.check_output(args)
    if x[-3:]==b'404':
        return None
    if x[-3:]!=b'200':
        raise ConnectionError((url,x[-3:]))
    return x[:-3]


def filename(day):
    assert date.fromisoformat(day).isoformat()==day
    return f'BTCUSDT-aggTrades-{day}.zip'


def get_hash(folder,day):
    name = filename(day)
    url = PREFIX+name
    check = folder/(name+'.CHECKSUM')
    if not check.exists():
        value = fetch(url+'.CHECKSUM',45)
        if value is None:
            return (day,'no_checksum',url,'')
        check.write_bytes(value)
    digest,record = check.read_text().split()
    assert re.fullmatch('[0-9a-f]{64}',digest) and record.lstrip('*')==name
    return (day,'ok',url,digest)


def write_index(folder,target):
    days = sorted(segments(calls().t))
    assert len(days)==592
    folder.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(4) as workers:
        rows = []
        for j,r in enumerate(workers.map(lambda d:get_hash(folder,d), days)):
            rows.append(r)
            if (j+1)%100==0:
                print(j+1,'days checked',flush=True)
    out = pd.DataFrame(rows,columns=['day','status','url','sha256'])
    print(out.status.value_counts().to_dict())
    out.to_csv(target,index=False,mode='x',lineterminator='\n')


if __name__=='__main__':
    assert __debug__
    write_index(*map(Path,sys.argv[1:]))
