"""Cache the public historical OKX tape files outside the checkout. No account access."""
import argparse
import datetime as dt
import hashlib
from pathlib import Path
import subprocess
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile


def sources():
    for j in range(185):
        d = dt.date(2025,12,16)+dt.timedelta(days=j)
        label = d.strftime('%Y%m%d')
        url = f'https://www.okx.com/cdn/okex/traderecords/trades/daily/{label}/BTC-USDT-SWAP-trades-{d}.zip'
        yield label,url


def digest(f):
    with f.open('rb') as fp:
        return hashlib.file_digest(fp,'sha256').hexdigest()


def retrieve(cache,item):
    label,url = item
    dst = cache/(label+'.zip')
    if not dst.exists():
        tmp = dst.with_suffix('.part')
        subprocess.run(['curl','-fsSL','--max-time','100','--retry','2',url,'-o',str(tmp)],check=True)
        with ZipFile(tmp) as archive:
            assert len(archive.namelist())==1
        tmp.replace(dst)
    print(label,dst.stat().st_size,flush=True)


def main(cache):
    cache.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(retrieve,cache,item) for item in sources()]
        for f in futures:
            f.result()


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',type=Path,required=True)
    main(parser.parse_args().cache)
