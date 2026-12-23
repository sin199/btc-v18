"""Cache only verified public USD-M BTCUSDT daily metrics, no credentials."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date,timedelta
from hashlib import sha256
from pathlib import Path
import subprocess,sys

URL = 'https://data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/'
BEGIN,STOP = date(2022,9,16),date(2026,12,23)


def dates():
    return [str(BEGIN+timedelta(days=i)) for i in range((STOP-BEGIN).days)]


def name(day):
    return 'BTCUSDT-metrics-'+day+'.zip'


def pair(folder,day):
    f = name(day)
    raw = (folder/f).read_bytes()
    digest = sha256(raw).hexdigest()
    if (folder/(f+'.CHECKSUM')).read_text().split()!=[digest,f]:
        raise ValueError('checksum mismatch '+day)
    return raw,digest


def fetch(folder,day):
    f = name(day)
    for item in [f,f+'.CHECKSUM']:
        if not (folder/item).exists():
            a = subprocess.run(['curl','-fsS','--retry','2','--retry-delay','1','--max-time','18',
                                URL+item],capture_output=True)
            if a.returncode:
                print(day,item,a.returncode,a.stderr.decode()[-130:],flush=True)
                return False
            (folder/item).write_bytes(a.stdout)
    pair(folder,day)
    return True


if __name__=='__main__':
    dest = Path(sys.argv[1])
    dest.mkdir(exist_ok=True,parents=True)
    with ThreadPoolExecutor(8) as pool:
        result = list(pool.map(lambda d:fetch(dest,d),dates()))
    print('pairs',sum(result),'expected',len(result))
