"""Second implementation of minute alignment and public archive integrity, without pandas."""
import csv
from datetime import datetime, timezone
from hashlib import sha256
from io import TextIOWrapper
import json
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np

ROOT = Path(__file__).resolve().parent
M = 60000


def utc(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()) * 1000


def records(tag):
    with (ROOT / 'sources.csv').open() as f:
        return [r for r in csv.DictReader(f) if r['tag'] == tag]


def series(folder, name):
    chunks = []
    for row in records(name):
        arr = np.load(folder / (name + '-' + row['month'] + '.npy'), allow_pickle=False)
        assert sha256(arr.tobytes()).hexdigest() == row['normalized']
        chunks.append(arr)
    data = np.concatenate(chunks)
    step = M*480 if name == 'fee' else M
    assert np.array_equal(data[:, 0], np.arange(utc('2021-01-01'), utc('2026-12-01'), step))
    return data


def inspect(folder, tag):
    observed = partial = absent = zero = 0
    info = records(tag)
    assert len(info) == 71
    for r in info:
        path = folder / (tag + '-' + r['month'] + '.zip')
        arr = np.load(path.with_suffix('.npy'), allow_pickle=False)
        assert sha256(arr.tobytes()).hexdigest() == r['normalized']
        assert sha256(path.read_bytes()).hexdigest() == r['sha256']
        scale = 1000 if tag == 'spot' and r['month'] >= '2025-01' else 1
        step = 480*M if tag == 'fee' else M
        start = utc(r['month'] + '-01')
        old = -1
        controls = ['rows','zero','partial']
        counts = dict.fromkeys(controls, 0)
        replica = np.full_like(arr, np.nan)
        replica[:, 0] = start + step*np.arange(len(arr))
        with ZipFile(path) as data:
            assert data.namelist() == [Path(r['url']).stem+'.csv']
            with data.open(data.namelist()[0]) as stream:
                for line, fields in enumerate(csv.reader(TextIOWrapper(stream, encoding='ascii'))):
                    if line == 0 and not fields[0].isdigit():
                        continue
                    counts['rows'] += 1
                    ts = int(fields[0])
                    offset = round((ts/scale-start)/step)
                    assert old < offset < len(arr)
                    old = offset
                    slot = start + offset*step
                    if tag == 'fee':
                        assert abs(ts-slot) <= 1000 and int(fields[1]) == 8
                        replica[offset, 1] = float(fields[2])
                        continue
                    assert ts == slot*scale
                    if tag != 'mark' and float(fields[5]) == 0:
                        counts['zero'] += 1
                    if int(fields[6]) != ts+step*scale-1:
                        assert tag == 'spot' and ts <= int(fields[6]) < ts+step*scale
                        counts['partial'] += 1
                        continue
                    cols = [4] if tag == 'mark' else [1,2,3,4,5,7,9,10]
                    replica[offset, 1:] = [float(fields[j]) for j in cols]
        for c in controls:
            assert counts[c] == int(r[c])
        assert len(arr)-counts['rows'] == int(r['absent'])
        observed += counts['rows']
        partial += counts['partial']
        zero += counts['zero']
        absent += int(r['absent'])
        np.testing.assert_array_equal(arr, replica, err_msg=str(path.name))
    return dict(rows=observed, partial=partial, absent=absent, zero=zero, archives=len(info))


if __name__ == '__main__':
    assert __debug__
    rec = {}
    for tag in ('coin','perp','spot','mark','fee'):
        rec[tag] = inspect(Path(sys.argv[1]), tag)
        print(tag, rec[tag], flush=True)
    with Path(sys.argv[2]).open('x') as fh:
        print(json.dumps(rec, sort_keys=True, indent=2), file=fh)
