"""Cache checksummed public Binance BTCUSDT depth snapshots. Never replace a pinned input."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import date, timedelta
import hashlib
from pathlib import Path
import subprocess
import sys

PREFIX = 'https://data.binance.vision/data/futures/um/daily/bookDepth/BTCUSDT/'
FIRST, FINAL = date(2023,1,1), date(2026,12,1)
DAYS = [(FIRST+timedelta(days=i)).isoformat() for i in range((FINAL-FIRST).days)]


def get(url):
    result = subprocess.check_output(['curl','--silent','--show-error','--location','--max-time','60',
                                      '--retry','3','--retry-delay','2','--write-out','%{http_code}',url])
    if result[-3:]==b'404':
        return None
    if result[-3:]!=b'200':
        raise ValueError((url,result[-3:]))
    return result[:-3]


def recover(cache,day):
    name = f'BTCUSDT-bookDepth-{day}.zip'
    url = PREFIX+name
    data = cache/name
    check = cache/(name+'.CHECKSUM')
    def record(status,digest='',size=0):
        return dict(day=day,status=status,url=url,sha256=digest,bytes=size)
    if not check.is_file():
        content = get(url+'.CHECKSUM')
        if content is None:
            return record('no_checksum')
        assert content.decode('ascii').split()[1].lstrip('*')==name
        check.write_bytes(content)
    digest, expected = check.read_text().split()
    assert expected.lstrip('*')==name and len(digest)==64
    raw = data.read_bytes() if data.exists() else get(url)
    if raw is None:
        return record('no_zip',digest)
    assert hashlib.sha256(raw).hexdigest()==digest, name
    if not data.exists():
        data.write_bytes(raw)
    return record('ok',digest,len(raw))


def main(cache,target,reference):
    cache.mkdir(parents=True,exist_ok=True)
    prior = {}
    if reference:
        with reference.open() as f:
            prior = {r['day']:r for r in csv.DictReader(f)}
        assert list(prior)==DAYS
    results,failed = {},[]
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(recover,cache,d):d for d in DAYS if not prior or prior[d]['status']=='ok'}
        for i,f in enumerate(as_completed(futures),1):
            day = futures[f]
            try:
                row = f.result()
                if prior:
                    assert {k:str(v) for k,v in row.items()}==prior[day],day
                results[day] = row
            except Exception as err:
                print(day,type(err).__name__,str(err)[:200],flush=True)
                failed.append(day)
            if i%100==0 or i==len(futures):
                print('daily checks',i,len(futures),'errors',len(failed),flush=True)
    assert not failed, failed[:10]
    if prior:
        results.update({d:r for d,r in prior.items() if r['status']!='ok'})
    assert len(results)==len(DAYS)
    with target.open('x') as f:
        w = csv.DictWriter(f,fieldnames=['day','status','url','sha256','bytes'],lineterminator='\n')
        w.writeheader()
        w.writerows(results[d] for d in DAYS)
    omitted = [d for d,r in results.items() if r['status']!='ok']
    print(len(omitted),'missing, first ten',sorted(omitted)[:10])


if __name__=='__main__':
    assert __debug__
    main(Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3]) if len(sys.argv)>3 else None)
