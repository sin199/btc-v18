"""Download Binance public ZIPs outside the tree and check against official checksums."""
import csv
import datetime as dt
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
DAY = dt.timedelta(days=1)
BASE = 'https://data.binance.vision/data/futures/um/'


def files():
    d = dt.date(2021, 12, 1)
    while d < dt.date(2026, 12, 1):
        if d.day == 1:
            m = d.isoformat()[:7]
            yield 'premium', m, BASE + f'monthly/premiumIndexKlines/BTCUSDT/1m/BTCUSDT-1m-{m}.zip'
        if d.day == 31 or d.year >= 2022:
            yield 'metrics', str(d), BASE + f'daily/metrics/BTCUSDT/BTCUSDT-metrics-{d}.zip'
        d += DAY


def get(url):
    raw = subprocess.check_output(['curl', '-sSL', '--max-time', '35', '--retry', '3',
                                   '--retry-delay', '2', '-w', '%{http_code}', url])
    code = raw[-3:]
    if code == b'404':
        return None
    if code != b'200':
        raise RuntimeError((url, code))
    return raw[:-3]


def obtain(folder, key):
    kind, tag, url = key
    path = folder/f'{kind}-{tag}.zip'
    cs = path.with_suffix('.zip.CHECKSUM')
    if not cs.exists():
        blob = get(url+'.CHECKSUM')
        if blob is None:
            return (*key, 'absent', 0)
        cs.write_bytes(blob)
    digest, name = cs.read_text().split()
    assert url.split('/')[-1] == name.lstrip('*') and len(digest) == 64
    blob = path.read_bytes() if path.exists() else get(url)
    assert blob and hashlib.sha256(blob).hexdigest() == digest, url
    if not path.exists():
        tmp = path.with_suffix('.partial')
        tmp.write_bytes(blob)
        tmp.replace(path)
    with ZipFile(path) as z:
        assert z.namelist() == [url.split('/')[-1][:-4]+'.csv'], path
        assert z.testzip() is None
    return (*key, digest, len(blob))


def main(folder, out):
    folder.mkdir(parents=True, exist_ok=True)
    def one(arg):
        try:
            return obtain(folder,arg)
        except Exception as exc:
            print(arg[:2], str(exc)[:120],flush=True)
            return None
    with ThreadPoolExecutor(6) as pool:
        data = []
        for i,row in enumerate(pool.map(one,files()),1):
            data.append(row)
            if i%100 == 0:
                print('checked', i, flush=True)
    if None in data:
        raise RuntimeError(f'{data.count(None)} unverified files. Correct errors and rerun.')
    with out.open('x', newline='') as f:
        w = csv.writer(f,lineterminator='\n')
        w.writerow(['kind','date','url','sha256','bytes'])
        w.writerows(data)
    print('requested',len(data),'missing',sum(r[3]=='absent' for r in data))


if __name__ == '__main__':
    assert __debug__
    main(Path(sys.argv[1])/'extra',Path(sys.argv[2]))
