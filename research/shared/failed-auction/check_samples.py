"""Reparse one predetermined day per month from the public ZIP with csv and exact decimal units."""
import argparse
import csv
from decimal import Decimal
from hashlib import sha256
import json
from io import BytesIO, TextIOWrapper
from pathlib import Path
import subprocess
from zipfile import ZipFile

import numpy as np
import pandas as pd
from check_inputs import ROOT, M


def verify(row,folder,archives):
    name=row.url.split('/')[-1]
    assert name=='BTCUSDT-aggTrades-'+row.day+'.zip'
    data=None
    for d in archives:
        if (d/name).exists():
            buf=(d/name).read_bytes()
            if sha256(buf).hexdigest()==row.sha256:
                data=buf
                break
    if data is None:
        data=subprocess.check_output(['curl','-fsSL','--max-time','90','--retry','2',row.url])
    assert sha256(data).hexdigest()==row.sha256
    with np.load(folder/(row.day+'.npz')) as z:
        table=z['ticks']
        targets=set(map(int,z['times']//M))
    assert sha256(table.tobytes()).hexdigest()==row.slice_sha256
    i=n=0
    with ZipFile(BytesIO(data)) as z:
        with z.open(name[:-4]+'.csv') as f:
            it=csv.reader(TextIOWrapper(f,encoding='ascii'))
            names=next(it)
            assert names[:7]==['agg_trade_id','price','quantity','first_trade_id','last_trade_id',
                                'transact_time','is_buyer_maker']
            for vals in it:
                n+=1
                ts=int(vals[5])
                if ts//M not in targets:
                    continue
                cents=Decimal(vals[1])*100
                quantity=Decimal(vals[2])*1000000
                sign={'true':-1,'false':1}[vals[6].lower()]
                assert table[i].tolist()==[int(vals[0]),ts,cents,quantity,sign]
                i+=1
    assert i==len(table)==row.saved and n==row.rows
    return dict(day=row.day, scanned=n, verified=i)


if __name__=='__main__':
    assert __debug__
    cli=argparse.ArgumentParser()
    cli.add_argument('folder',type=Path)
    cli.add_argument('out',type=Path)
    cli.add_argument('--archives',type=Path,nargs='*',default=[])
    a=cli.parse_args()
    source=pd.read_csv(ROOT/'tick_sources.csv')
    found=[]
    for row in source[source.day.str.endswith('-15')].itertuples():
        found.append(verify(row,a.folder,a.archives))
        print(found[-1],flush=True)
    assert len(found)==12
    with a.out.open('x') as fh:
        print(json.dumps(found,indent=2,sort_keys=True),file=fh)
