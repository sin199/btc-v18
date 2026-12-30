"""Verify all spot minutes needed for RF01 directly from Binance monthly ZIPs."""
from pathlib import Path
import csv
import json
import sys

import numpy as np


def run(cache, bars, archive):
    sys.path.insert(0, str(archive))
    from margin_clock.audit_binance import read, require, units, M, S, E
    a = np.load(bars / 'spot.npy', mmap_mode='r', allow_pickle=False)
    with (archive / 'sources.csv').open() as f:
        pins = sorted((r['month'], r['sha256']) for r in csv.DictReader(f)
                      if r['tag'] == 'spot' and '2023-11' <= r['month'] < '2026-12')
    start = i = (1698796800000 - S) // M
    for month, digest in pins:
        k = 1000 if month >= '2025-01' else 1
        parsed = []
        for row in read(cache, 'spot-' + month, digest):
            at = S + (i + len(parsed)) * M
            require(int(row[0]) == at*k and int(row[6])+1 == (at+M)*k, 'bad time')
            parsed.append([*(units(x, 100) for x in row[1:5]), units(row[5], 10**8),
                           units(row[9], 10**8), int(row[8])])
        require(np.array_equal(parsed, a[i:i+len(parsed)]), month)
        i += len(parsed)
    require(i == (E-S)//M and len(pins) == 37, 'coverage')
    print(json.dumps(dict(months=len(pins), minutes=i-start, columns=7, errors=0)))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
