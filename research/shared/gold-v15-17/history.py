"""Use the public HistData XAUUSD ASCII M1 download form, no account."""
import csv, hashlib, json, re, subprocess as sp, sys, time, urllib.parse as url, zipfile
from pathlib import Path
import pandas as pd
import numpy as np

HERE=Path(__file__).resolve().parent
folder=Path(sys.argv[1]).resolve()
folder.mkdir(parents=True,exist_ok=True)
def download(ym):
    site='https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/xauusd/'+ym[:4]+'/'+str(int(ym[4:]))
    name=folder/('hist-'+ym+'.zip')
    if not zipfile.is_zipfile(name):
        html=sp.check_output(['curl','-fsSL','--max-time','30',site]).decode()
        form=html.split('<form id="file_down"')[1].split('</form>')[0]
        fields=dict(re.findall(r'name="([^"]+)"[^>]*value="([^"]*)"',form))
        assert fields['fxpair']=='XAUUSD' and fields['tk']
        sp.run(['curl','-fsS','--max-time','50','-e',site,'-o',name,'--data-binary','@-',
                'https://www.histdata.com/get.php'],input=url.urlencode(fields).encode(),check=True)
        time.sleep(1)
    with zipfile.ZipFile(name) as z:
        blob=z.read(next(n for n in z.namelist() if n.endswith('.csv')))
    import io
    df=pd.read_csv(io.BytesIO(blob),sep=';',names=['time','o','h','l','c','ignored'],usecols=range(5))
    df.index=pd.to_datetime(df.pop('time'),format='%Y%m%d %H%M%S')+pd.Timedelta(hours=5)
    return (ym,len(df),hashlib.sha256(blob).hexdigest(),site),df
items=[download(str(p).replace('-','')) for p in pd.period_range('2025-11','2026-11',freq='M')]
with (folder/'sources.csv').open('w') as f:
    w=csv.writer(f,lineterminator='\n'); w.writerow(['month','rows','sha256_csv','source'])
    w.writerows(i[0] for i in items)
if (HERE/'sources.csv').exists():
    assert (HERE/'sources.csv').read_bytes()==(folder/'sources.csv').read_bytes(),'Source changed. Preserve both snapshots separately.'
a=pd.concat(i[1] for i in items)
a=a[(a.index>='2025-11-14 05:00')&(a.index<'2026-11-14 05:00')]
drop=a.index.duplicated(keep=False)
print("removed every row at duplicate minutes",drop.sum(),len(a.index[drop].unique()))
a=a[~drop].sort_index()
assert a.index.is_monotonic_increasing and not a.index.has_duplicates
assert (a.l<=a[['o','c']].min(axis=1)).all() and (a.h>=a[['o','c']].max(axis=1)).all() and (a.l>0).all()
def group(n):
    # All labels denote when the bucket is fully in the past. Never fill a missing bar.
    rule=str(n)+'min'
    spec=a.resample(rule,closed='left',label='right',offset='22h' if n==240 else '23h')
    z=spec.agg(dict(o='first',h='max',l='min',c='last')).dropna()
    if n==5:
        z=z[(spec.c.count().reindex(z.index)==5)]
    t=(z.index-pd.Timestamp('1970-01-01'))//pd.Timedelta(milliseconds=1)
    return [[int(x),*y] for x,y in zip(t,z.to_numpy().tolist())]
tape={k:group(m) for k,m in [('five',5),('hour',60),('four',240),('day',1440)]}
print(a.index[0],a.index[-1],len(a),[(k,len(v)) for k,v in tape.items()])
(folder/'history.json').write_text(json.dumps(tape,separators=(',',':')))
