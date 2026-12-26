"""Availability audit only. No imported features, decisions, labels or repairs."""
from concurrent.futures import ThreadPoolExecutor
import csv, hashlib, io, subprocess, sys
from pathlib import Path
from zipfile import ZipFile
from datetime import datetime,timezone


def get(url):
    blob=subprocess.check_output(['curl','--max-time','45','-sSL','--retry','3','--retry-delay','1','-w','%{http_code}',url])
    if blob[-3:]==b'404':
        return None
    assert blob[-3:]==b'200',url
    return blob[:-3]


def audit(folder,tag,market,day):
    symbol='BTCUSD_PERP' if tag=='coin' else 'BTCUSDT'
    name=f'{symbol}-1m-{day}.zip'
    url=f"https://data.binance.vision/data/futures/{market}/daily/{'klines' if tag=='coin' else 'markPriceKlines'}/{symbol}/1m/{name}"
    path=folder/(tag+'-'+name)
    check=path.with_suffix('.zip.CHECKSUM')
    if not check.is_file():
        rec=get(url+'.CHECKSUM')
        if rec is None:
            return [tag,day,url,'no_checksum',0,0]
        check.write_bytes(rec)
    digest,expected=check.read_text().strip().split()
    assert expected.lstrip('*')==name
    data=path.read_bytes() if path.is_file() else get(url)
    assert data and hashlib.sha256(data).hexdigest()==digest
    if not path.is_file():
        path.write_bytes(data)
    start=int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()*1000)
    times=set()
    valid=0
    with ZipFile(path) as z:
        for row in csv.reader(io.StringIO(z.read(name[:-3]+'csv').decode())):
            if not row[0].isdigit():
                continue
            offset=(int(row[0])-start)/60000
            assert 0<=offset<1440 and int(offset)==offset and offset not in times
            times.add(offset)
            valid+=int(float(row[4])>0 and (tag!='coin' or float(row[5])>0))
    return [tag,day,url,digest,len(times),valid]


if __name__=='__main__':
    assert __debug__
    folder,out=map(Path,sys.argv[1:])
    folder.mkdir(exist_ok=True)
    events=[('coin','cm',f'2023-08-{k}') for k in range(28,32)]
    events += [('mark','um',d) for d in ['2023-02-24','2024-08-12','2026-06-29']]
    with ThreadPoolExecutor(3) as pool:
        records=list(pool.map(lambda x:audit(folder,*x),events))
    with out.open('x',newline='') as file:
        w=csv.writer(file,lineterminator='\n')
        w.writerow(['tag','day','url','sha256','minutes','valid'])
        w.writerows(records)
    print([(r[0],r[1],r[-2:]) for r in records])
