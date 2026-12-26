"""Redownload the agreed days from public archive endpoints. Use isolated output folders."""
import csv
import hashlib
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from spot.source import require

LOC = Path(__file__).resolve().parent
ROOT = LOC.parents[1]
HOST = 'https://data.binance.vision/data/futures/um/daily/'


def pairs():
    with (LOC.parent/'quality/review/by_day.csv').open() as f:
        delta = {date.fromisoformat(r['day']): int(r['delta']) for r in csv.DictReader(f)}
    used = set()
    for d in sorted(delta):
        if delta[d]:
            chosen = min((s for s in delta if delta[s] == 0 and d.month == s.month and
                          d.year == s.year and s not in used), key=lambda s: (abs(s-d), s))
            used.add(chosen)
            yield str(d), str(chosen)


def url(day, kind):
    require('2023-12-01' <= date.fromisoformat(day).isoformat() == day < '2026-12-01', day)
    require(kind in ('trades', 'aggTrades', '1m'), kind)
    stem = 'klines/BTCUSDT/1m' if kind == '1m' else kind+'/BTCUSDT'
    return f'{HOST}{stem}/BTCUSDT-{kind}-{day}.zip'


def transfer(path, link):
    if not path.exists():
        tmp = path.with_suffix(path.suffix+'.pending')
        subprocess.run(['curl', '-fSs', '--proto', '=https', '--retry', '3', '--max-time', '220',
                        '--retry-delay', '1', '-o', str(tmp), link], check=True)
        tmp.replace(path)


def get(args):
    cache, day, pair, role, kind, expected = args
    link = url(day, kind)
    path = cache/link.split('/')[-1]
    check = path.with_suffix('.zip.CHECKSUM')
    transfer(check, link+'.CHECKSUM')
    h, name = check.read_text().split()
    require(name.lstrip('*') == path.name and re.fullmatch('[a-f0-9]{64}', h), path.name)
    if expected:
        require(expected == h, (day, kind, 'archive version differs'))
    transfer(path, link)
    with path.open('rb') as f:
        require(hashlib.file_digest(f, 'sha256').hexdigest() == h, path.name)
    return [day, pair, role, kind, h, path.stat().st_size, link]


def run(cache, output):
    cache.mkdir(exist_ok=True, parents=True)
    prior = {}
    for source in [ROOT/'tape/sources.csv', LOC.parent/'prints/archives.csv']:
        with source.open() as f:
            prior.update((row['url'], row['sha256']) for row in csv.DictReader(f))
    daily = []
    for bad, control in pairs():
        for day, role in [(bad, 'outlier'), (control, 'matched')]:
            for kind in ['trades', 'aggTrades', '1m']:
                want = prior[url(day, kind)] if kind != '1m' else None
                daily.append((cache, day, bad, role, kind, want))
    require(len(daily) == 42, 'unexpected sample')
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(get, daily))
    with output.open('x', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow('day pair role kind sha256 size url'.split())
        w.writerows(rows)
    print(len(rows), 'ZIPs verified', sum(row[-2] for row in rows), 'bytes')


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
