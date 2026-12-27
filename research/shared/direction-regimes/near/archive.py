"""Fetch only public, pre-December Binance Vision archives. Support offline digest checks."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
import csv
import os
import subprocess
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
HOST = 'https://data.binance.vision/data/futures/um/'
LOCK = {
    'depth/sources.csv': 'de591f3f05848eff959e601943cdbc0099bb71ecaac0b089b21e6da5f4825858',
    'sources.csv': '0f93f2448b8c13785e45edfbb0b3eb7fc0b29b68dac90f2948193e343c1efd1a',
    'locked/calls.csv.gz': 'a10a923c5a36122eb73b97769a33babb1ad5805197788a662c9d7c6bb9237173',
    'phase/locked/calls15.csv.gz': '2e0a2e9c9d74248c5a00ceeee5140247140ce5062535d42364bbd92d23ca2b8c',
    'spot/quality/locked/decisions.csv': 'fe2e3c72252dcd96f0081c71ab5ddf1ff4bb648965bc81ea4a1124b38b76c242',
    'spot/transfer/locked/decisions.csv': '66ccddbfe56f857106ca84a32a221897f209ca6df3c9b7d79b516acad1a6b1b8',
    'observed/primary_waves.csv.gz': '2deba5985c777652acfc9a52260a077542327c9170e8fe403989a03dfc485b74',
    'spot/prints/results/quote.csv.gz': 'bb092dc4b4600a5dba203cab7595f34ea9aeeb9e8c13dcd0144ceb44723f35ef',
    'spot/transfer/results/quotes.csv.gz': '418d4d52ee75b4c664ca546c0e956ca121886948371bedc815cfaa350389fec5',
    'spot/prints/rollup.csv': '7da806ea7dced31e7ef4cd6fa7ad96627ee6ebe68f24366c25cbab410d05e38b',
    'spot/transfer/rollup.csv': '40dd9720070d116fd894f74d9ce3b73bb629ffc6f2b0f8848bcee7ae8af762e2'
}


def check(ok, why):
    if not ok:
        raise ValueError(why)


def fingerprint(path):
    h = sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(2**20), b''):
            h.update(b)
    return h.hexdigest()


def pinned(name):
    path = BASE / name
    check(fingerprint(path) == LOCK[name], name)
    return path


def inventory():
    days = [str(date(2026, 1, 1)+timedelta(days=i)) for i in range(334)]
    with pinned('depth/sources.csv').open() as f:
        books = {r['day']: r for r in csv.DictReader(f) if r['day'].startswith('2026-')}
    check(sorted(books) == days, 'depth calendar')
    check([k for k in days if books[k]['status'] != 'ok'] == ['2026-10-08'], 'missing dates')
    rows = [('book', k, books[k]['url'], books[k]['sha256']) for k in days]
    with pinned('sources.csv').open() as f:
        for r in csv.DictReader(f):
            if r['tag'] in ('perp','fee','mark') and r['month'].startswith('2026-'):
                rows.append((r['tag'], r['month'], r['url'], r['sha256']))
    check(len(rows)==367 and all(u.startswith(HOST) for _,_,u,_ in rows), 'manifest')
    return rows


def fetch(url, missing=False):
    check(url.startswith(HOST) and '..' not in url, 'domain')
    out = subprocess.check_output(['curl','--silent','--show-error','--retry','4',
                                   '--retry-delay','1','--max-time','120','--proto','=https',
                                   '--location','--write-out','%{http_code}',url])
    if missing:
        check(out[-3:]==b'404', ('missing file status changed', url, out[-3:]))
        return b''
    check(out[-3:]==b'200', (url, out[-3:]))
    return out[:-3]


def obtain(folder, row):
    kind, day, url, expected = row
    path = folder / (kind+'-'+day+'.zip')
    chk = folder / (path.name+'.CHECKSUM')
    if not expected:
        check(not path.exists(), 'absent archive unexpectedly present in cache')
        fetch(url+'.CHECKSUM', True)
        fetch(url, True)
        return [*row, 'missing_404', 0, 0]
    if not chk.exists():
        proof = fetch(url+'.CHECKSUM')
        h, name = proof.decode().split()
        check(h == expected and name.lstrip('*') == url.split('/')[-1], ('source changed',url))
        chk.write_bytes(proof)
    if not path.exists():
        data = fetch(url)
        check(sha256(data).hexdigest()==expected, url)
        pending = path.with_suffix('.part')
        pending.write_bytes(data)
        pending.replace(path)
    h, name = chk.read_text().split()
    check(h == expected == fingerprint(path) and name.lstrip('*') == url.split('/')[-1], path.name)
    with ZipFile(path) as z:
        files = z.infolist()
        check(len(files)==1 and files[0].filename == url.split('/')[-1][:-4]+'.csv', path)
        return [*row, 'ok', path.stat().st_size, files[0].file_size]


def verified(folder, kinds):
    """Offline read. Do not request any absent day or silently switch archives."""
    for kind, day, url, expected in inventory():
        if kind not in kinds:
            continue
        path = folder/(kind+'-'+day+'.zip')
        if not expected:
            check(not path.exists(), 'pinned missing day')
            yield kind, day, None
            continue
        check(fingerprint(path)==expected, str(path))
        yield kind, day, path


def main(folder, out):
    folder.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=int(os.getenv('NEAR_JOBS',4))) as pool:
        rows = []
        for n,r in enumerate(pool.map(lambda row:obtain(folder, row), inventory()),1):
            if not n%50:
                print('public archives', n, flush=True)
            rows.append(r)
    with out.open('x',newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['kind','date','url','sha256','status','zip_bytes','csv_bytes'])
        w.writerows(rows)
    print('verified',sum(r[4]=='ok' for r in rows), 'bytes', sum(r[5] for r in rows))


if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))
