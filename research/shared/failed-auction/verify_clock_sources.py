"""Validate every FA06 slice and independently parse the first qualifying day in each three-month block."""
import csv
from decimal import Decimal
from hashlib import sha256
from io import TextIOWrapper
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd
from check_inputs import ROOT, M, utc

DAY=1440*M
CUT=utc('2025-12-01')


def expected():
    f=pd.read_csv(ROOT/'locked/decisions.csv.gz')
    issued=f.loc[f.S==1,'t'].to_numpy()
    times=sorted(t+j*M for t in issued for j in (0,1,30,31))
    planned=pd.read_csv(ROOT/'clock_minutes.csv')
    np.testing.assert_array_equal(planned.minute,times)
    np.testing.assert_array_equal(planned.day,planned.minute//DAY)
    return {pd.Timestamp(day*DAY,unit='ms').strftime('%Y-%m-%d'):g.minute.to_numpy()
            for day,g in planned.groupby('day')}


def archive(folder,date):
    name='BTCUSDT-trades-'+date+'.zip'
    url='https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/'+name
    folder.mkdir(parents=True,exist_ok=True)
    for suf in ('.CHECKSUM',''):
        p=folder/(name+suf)
        if not p.is_file():
            payload=subprocess.check_output(['curl','--max-time','90','--retry','3','-fsSL',url+suf])
            p.write_bytes(payload)
    digest,target=(folder/(name+'.CHECKSUM')).read_text().split()
    assert target.lstrip('*')==name
    path=folder/name
    assert sha256(path.read_bytes()).hexdigest()==digest
    return path,digest


def validate_archive(path,tape,targets,meta):
    wanted=set(targets//M)
    scanned=verified=gaps=0
    last=None
    with ZipFile(path) as zf:
        assert zf.namelist()==[path.stem+'.csv']
        with zf.open(zf.namelist()[0]) as stream:
            rows=csv.reader(TextIOWrapper(stream,encoding='ascii'))
            assert next(rows)==['id','price','qty','quote_qty','time','is_buyer_maker']
            for record in rows:
                scanned+=1
                seq=int(record[0])
                if last is not None:
                    assert seq>last
                    gaps+=int(seq!=last+1)
                else:
                    assert seq==meta.first_id
                last=seq
                ts=int(record[4])
                if ts//M not in wanted:
                    continue
                price=Decimal(record[1])*100
                volume=Decimal(record[2])*1000000
                flag={'true':-1,'false':1}[record[5].lower()]
                assert tape[verified].tolist()==[seq,ts,price,volume,flag]
                verified+=1
    assert verified==len(tape)==meta.saved
    assert scanned==meta.rows and last==meta.last_id and gaps==meta.day_id_gaps
    return dict(rows=scanned,matched=verified)


def run(cache,out):
    plan=expected()
    earlier=sorted(d for d in plan if utc(d)<CUT)
    months=sorted({d[:7] for d in earlier})
    sampled=[next(d for d in earlier if d.startswith(m)) for m in months[::3]]
    assert len(sampled)==8
    if out=='download':
        for d in sampled:
            _,digest=archive(cache/'individual',d)
            print(d,digest,flush=True)
        return
    raw=pd.read_csv(ROOT/'clock_sources.csv')
    assert raw.day.tolist()==earlier and len(raw)==487
    latest=pd.read_csv(ROOT/'fill_sources.csv')
    meta=pd.concat([raw,latest]).set_index('day')
    assert meta.index.is_unique and (meta.first_id.values[1:]>meta.last_id.values[:-1]).all()
    evidence={}
    n=0
    for day,minutes in plan.items():
        sub=cache/('clock_fills' if utc(day)<CUT else 'fills')
        row=meta.loc[day]
        with np.load(sub/(day+'.npz'),allow_pickle=False) as src:
            targets=src['times']
            if utc(day)<CUT:
                assert np.array_equal(targets,minutes)
            else:
                assert set(minutes).issubset(targets)
            a=src['ticks']
        assert len(targets)==row.requested and len(a)==row.saved
        assert sha256(a.tobytes()).hexdigest()==row.slice_sha256
        assert row.first_id<=a[0,0]<=a[-1,0]<=row.last_id
        assert np.all(np.diff(a[:,0])>0) and np.all(np.diff(a[:,1])>=0)
        assert np.all(a[:,2:4]>0) and np.all(abs(a[:,4])==1)
        if utc(day)<CUT:
            assert np.isin(a[:,1]//M,minutes//M).all()
            n+=len(a)
        if day in sampled:
            path,digest=archive(cache/'individual',day)
            assert digest==row.sha256
            evidence[day]=validate_archive(path,a,minutes,row)
            print(day,evidence[day],flush=True)
    results=dict(days=len(plan),earlier=len(raw),earlier_saved=n,
                 earlier_scanned=int(raw.rows.sum()),samples=evidence)
    with Path(out).open('x') as fp:
        print(json.dumps(results,sort_keys=True,indent=2),file=fp)


if __name__=='__main__':
    assert __debug__
    run(Path(sys.argv[1]),sys.argv[2])
