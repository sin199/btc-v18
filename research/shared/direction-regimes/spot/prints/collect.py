"""Stream trading windows from fingerprinted archives. No post-90s prices sent to predictors."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from zipfile import ZipFile
import csv
import json
import os
import shutil
import subprocess
import sys
import numpy as np

from spot.prints.source import PATH, SPAN, partitions, download
from spot.source import require, stamps

FORMAT = ['kind', 'date', 'zip_sha256', 'bytes', 'total_records', 'selected_records',
          'jump_pairs_day', 'jump_intervals_overlapping', 'backward_time', 'selected_seconds',
          'array_sha256']
COLUMNS = 14


def run_decoder(member, executable, kind, day, slots):
    midnight = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())*1000
    unit = 1000 if kind == 'spot' and day >= '2025-01-01' else 1
    slices = [str(f) for _, lo, hi, _ in slots for f in [lo, hi]]
    cmd = [str(executable.resolve()), kind, str(midnight), str(unit), *slices]
    with TemporaryFile() as out, TemporaryFile() as err:
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=out, stderr=err) as p:
            try:
                with p.stdin:
                    shutil.copyfileobj(member, p.stdin, length=2**20)
            except BrokenPipeError:
                pass
            code = p.wait()
        err.seek(0)
        msg = err.read().decode()
        require(code == 0, (kind, day, code, msg))
        metrics = list(map(int, msg.split()))
        out.seek(0)
        a = np.fromfile(out, dtype='<i8').reshape(-1, COLUMNS)
    expect = sum(v-u for _, u, v, _ in slots)
    require(len(metrics) == 5 and len(a) == expect and a[:, 7].sum() == metrics[1], day)
    require(((a[:, 0] > 0) == (a[:, 7] > 0)).all(), 'empty seconds')
    require(((a[:, 8] > 0) == (a[:, 9] > 0)).all(), 'buy trigger')
    require(((a[:, 7] > a[:, 8]) == (a[:, 11] > 0)).all(), 'sell trigger')
    return a, metrics


def read(folder, name, meta):
    a = np.load(folder/(name+'.npy'), allow_pickle=False)
    require(a.shape == (int(meta['selected_seconds']), COLUMNS) and a.dtype == np.dtype('<i8'), name)
    require(sha256(a.tobytes()).hexdigest() == meta['array_sha256'], name)
    return a


def ensure(exe, cache, item, slots):
    kind, day, status, url, expected = item
    code = kind+'-'+day
    output = cache/(code+'.npy')
    log = cache/(code+'.json')
    if output.exists() and log.exists():
        info = json.loads(log.read_text())
        require(info['zip_sha256'] == expected and info['date'] == day and info['kind'] == kind, code)
        read(cache, code, info)
        return info
    # A temporary directory removes only this job's fresh downloads.
    with TemporaryDirectory(dir=cache) as work:
        here = cache if (cache / url.split('/')[-1]).exists() else Path(work)
        archive = download(here, item)
        with ZipFile(archive) as z:
            require(z.namelist() == [archive.stem+'.csv'], archive.name)
            with z.open(z.namelist()[0]) as f:
                a, summary = run_decoder(f, exe, kind, day, slots)
        row = [kind, day, expected, archive.stat().st_size, *summary, len(a), sha256(a.tobytes()).hexdigest()]
    info = dict(zip(FORMAT, row, strict=True))
    with output.with_suffix('.part').open('wb') as f:
        np.save(f, a, allow_pickle=False)
    output.with_suffix('.part').replace(output)
    log.with_suffix('.pending').write_text(json.dumps(info, sort_keys=True)+'\n')
    log.with_suffix('.pending').replace(log)
    return info


def run(exe, cache, target):
    cache.mkdir(exist_ok=True, parents=True)
    plan = partitions()
    with (PATH/'archives.csv').open() as f:
        rows = list(csv.reader(f))[1:]
    require([tuple(r[:2]) for r in rows] == list(plan), 'wrong input list')
    n = int(os.environ.get('PRINT_JOBS', '3'))
    require(1 <= n <= 4, 'worker count')
    good, failed = {}, []
    with ThreadPoolExecutor(n) as pool:
        jobs = {pool.submit(ensure, exe, cache, row, slots): key
                for row, (key, slots) in zip(rows, plan.items(), strict=True)}
        for i, job in enumerate(as_completed(jobs), 1):
            key = jobs[job]
            try:
                good[key] = job.result()
            except Exception as e:
                print(key, repr(e)[:300], flush=True)
                failed.append(key)
            if i % 40 == 0 or i == len(jobs):
                print(i, 'decoded', len(failed), 'failures',
                      sum(x['bytes'] for x in good.values()), 'bytes', flush=True)
            if len(failed) >= 5:
                for j in jobs:
                    j.cancel()
                break
    require(not failed, failed)
    with target.open('x', newline='') as f:
        w = csv.DictWriter(f, FORMAT, lineterminator='\n')
        w.writeheader()
        w.writerows(good[k] for k in plan)


def windows(folder, manifest, market, width):
    """Independently stored daily checksums are always rechecked. Slice before use."""
    require(market in ('spot', 'perp') and 0 < width <= (90 if market == 'spot' else SPAN), market)
    plan = partitions()
    with manifest.open() as f:
        rows = list(csv.DictReader(f))
    with (PATH/'archives.csv').open() as f:
        original = list(csv.DictReader(f))
    require(len(rows) == len(plan) == len(original), 'window dimensions')
    blocks = {}
    for row, source, ((kind, day), slots) in zip(rows, original, plan.items(), strict=True):
        require((row['kind'], row['date'], row['zip_sha256']) == (kind, day, source['sha256']), day)
        if kind != market:
            continue
        a = read(folder, kind+'-'+day, row)
        pos = 0
        for t, u, v, off in slots:
            stop = min(v-u, width-off)
            if stop > 0:
                if t not in blocks:
                    blocks[t] = np.full((width, COLUMNS), -1, dtype='<i8')
                blocks[t][off:off+stop] = a[pos:pos+stop]
            pos += v-u
        require(pos == len(a), day)
    require(all((b >= 0).all() for b in blocks.values()), 'missing slice')
    times = sorted(blocks)
    if market == 'perp':
        require(times == stamps(), 'clock mismatch')
    return times, np.stack([blocks[t] for t in times])


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
