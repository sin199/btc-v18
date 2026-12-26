"""Fetch only the spot seconds on the 590 UTC days containing an original G decision."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
import csv
import re
import subprocess
import sys
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = 'https://data.binance.vision/data/spot/daily/klines/BTCUSDT/1s/'
BEGIN = 1701388800000  # 2023-12-01
GAP = 1732924800000    # 2024-11-30
TEST = 1733011200000   # 2024-12-01
END = 1796083200000    # 2026-12-01
STEP = 60000
HOUR = 60 * STEP
DAY = 24 * HOUR
PINS = {
    'tape/locked/inputs.csv': 'c9234379751a2444e47861e1b1de1b3e3a8e9db7bfef7a8070e1ff21277b308d',
    'tape/locked/train.csv': '64c21fcf6d8cae2460e82e94dc0b0383c545b514b073d9bd4a133af54038c045',
    'locked/calls.csv.gz': 'a10a923c5a36122eb73b97769a33babb1ad5805197788a662c9d7c6bb9237173',
    'sources.csv': '0f93f2448b8c13785e45edfbb0b3eb7fc0b29b68dac90f2948193e343c1efd1a',
}


def require(test, msg):
    if not test:
        raise ValueError(msg)


def pinned(name):
    path = ROOT / name
    require(sha256(path.read_bytes()).hexdigest() == PINS[name], name)
    return path


def stamps():
    with pinned('tape/locked/inputs.csv').open() as f:
        times = [int(r['t']) for r in csv.DictReader(f)]
    require(len(times) == 980 and BEGIN <= times[0] < times[-1] < END, 'wrong G cohort')
    require(all(t % (HOUR // 2) == 0 for t in times), 'not UTC half hours')
    require(all(b - a >= HOUR for a, b in zip(times, times[1:])), 'cooldown')
    require(sum(t >= TEST for t in times) == 665, 'wrong test clock')
    return times


def by_day():
    days = {}
    for t in stamps():
        d = datetime.fromtimestamp(t // 1000, timezone.utc).date().isoformat()
        days.setdefault(d, []).append(t)
    require(len(days) == 590, 'wrong coverage')
    return days


def filename(d):
    require(date.fromisoformat(d).isoformat() == d and '2023-12-01' <= d < '2026-12-01', d)
    return f'BTCUSDT-1s-{d}.zip'


def get(url):
    require(url.startswith(BASE) and '..' not in url, 'unexpected source')
    cmd = ['curl', '--silent', '--show-error', '--max-time', '100', '--retry', '3',
           '--retry-delay', '1', '--proto', '=https', '--location', '--retry-connrefused',
           '--write-out', '%{http_code}', url]
    r = subprocess.check_output(cmd)
    if r[-3:] == b'404':
        return None
    require(r[-3:] == b'200', (url, r[-3:]))
    return r[:-3]


def fetch_one(folder, day, pin=None):
    name = filename(day)
    url = BASE + name
    check = folder / (name + '.CHECKSUM')
    file = folder / name
    if pin:
        require(pin['url'] == url and pin['day'] == day, day)
        if pin['status'] != 'ok':
            return pin
    if not check.exists():
        data = get(url + '.CHECKSUM')
        if data is None:
            require(not pin, day)
            return dict(day=day, status='no_checksum', url=url, sha256='', size=0)
        check.write_bytes(data)
    digest, record = check.read_text().split()
    require(record.lstrip('*') == name and re.fullmatch('[0-9a-f]{64}', digest), day)
    if pin:
        require(pin['sha256'] == digest, ('revised archive', day))
    if not file.exists():
        require(shutil.disk_usage(folder).free > 220 * 1024 ** 2, 'archive cache low on space')
        blob = get(url)
        if blob is None:
            require(not pin, day)
            return dict(day=day, status='no_zip', url=url, sha256=digest, size=0)
        require(sha256(blob).hexdigest() == digest, day)
        temp = file.with_suffix('.partial')
        temp.write_bytes(blob)
        temp.replace(file)
    require(sha256(file.read_bytes()).hexdigest() == digest, day)
    if pin:
        require(int(pin['size']) == file.stat().st_size, day)
    return dict(day=day, status='ok', url=url, sha256=digest, size=file.stat().st_size)


def run(folder, target, existing=None):
    days = list(by_day())
    folder.mkdir(parents=True, exist_ok=True)
    pins = {}
    if existing:
        with existing.open() as f:
            pins = {r['day']: r for r in csv.DictReader(f)}
        require(list(pins) == days, 'manifest changed')
    with ThreadPoolExecutor(5) as pool:
        rows = []
        for i, row in enumerate(pool.map(lambda d: fetch_one(folder, d, pins.get(d)), days), 1):
            rows.append(row)
            if i % 50 == 0 or i == len(days):
                print(i, 'archives checked', sum(int(r['size']) for r in rows), flush=True)
    with target.open('x', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    print('usable:', sum(r['status'] == 'ok' for r in rows), '/', len(rows))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
