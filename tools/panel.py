"""Build a deterministic supplement to web/archive.json from verified, closed bars."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / 'research'
STUDY = RESEARCH / 'codex-b/versions'
BAR = 300_000
METHODS = ('V18', 'Neutral', 'V15', 'V16', 'V17.1', 'R17x', 'Combined')


def read(path):
    with path.open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def verify(directory, names):
    expected = {n: h for h, n in (line.split('  ', 1) for line in
                (directory / 'SHA256SUMS').read_text().splitlines())}
    for name in names:
        if hashlib.sha256((directory / name).read_bytes()).hexdigest() != expected[name]:
            raise ValueError(f'Unexpected input {name}')


def build():
    verify(STUDY, ['results/' + name + '.csv' for name in ('summary', 'stress', 'opportunities')])
    summary = read(STUDY / 'results/summary.csv')
    stress = read(STUDY / 'results/stress.csv')
    reasons = {(r['venue'], int(r['e'])): r['reason']
               for r in read(STUDY / 'results/opportunities.csv') if r['method'] == 'V18'}
    archive = json.loads((ROOT / 'web/archive.json').read_text())
    out = {}
    for k, name, width in [('bn', 'binance.bin', 10), ('okx', 'okx.bin', 9)]:
        digest = next(line.split()[0] for line in (RESEARCH / 'CHECKSUMS').read_text().splitlines()
                      if line.endswith('  ' + name))
        data = (RESEARCH / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f'Unexpected bars {k}')
        bars = list(struct.iter_unpack(f'<{width}d', data))
        first = int(bars[0][0])
        paths, events, comparisons = {}, {}, {}
        out[k] = dict(paths=paths, events=events, comparisons=comparisons)
        for venue, _, t, s, close, end, right, _, net in archive:
            if venue != k:
                continue
            i = (t - first) // BAR - 1
            assert 275 * 288 <= i < len(bars) - 12 and bars[i][0] + BAR == t
            path = [r[4] for r in bars[i:i+13]]
            entries = [bars[i+j][1] for j in (1, 2, 3)]
            assert path[0] == close and path[-1] == end and (s * (end-close) > 0) == right
            assert abs(1e4*s*(end/entries[1]-1) - 10*(1+end/entries[1]) - net) <= .000501
            paths[t] = [entries, path]
        for r in read(RESEARCH / 'ref/events.csv'):
            if r['k'] != k or r['method'] not in ('R15', 'Price'):
                continue
            method = r['method']
            detail = reasons[k, int(r['e'])] if method == 'R15' else None
            hit = int(float(r['hitT'])) if r['hitT'] else None
            assert bool(hit) == (r['reason'] == 'hit')
            if detail:
                assert (detail == 'hit') == bool(hit)
            events.setdefault(method, []).append([
                int(r['t']), int(r['d']), float(r['start']), float(r['end']),
                int(r['window']), hit, r['reason'], detail
            ])
        for side in ('all', 'long', 'short'):
            rows = {r['method']: r for r in summary if r['venue'] == k and r['side'] == side}
            table = []
            for method in METHODS:
                if method == 'V16' and k == 'okx':
                    continue
                r = rows[method]
                costs = {f"{x['delay']}/{x['fee']}/{x['slip']}": float(x['net_bp'])
                         for x in stress if x['venue'] == k and x['side'] == side
                         and x['method'] == method and x['minutes'] == '60'}
                assert len(costs) == 12 and costs['5/5/2'] == float(r['net_bp'])
                table.append(dict(method=method, n=int(r['n']), right=int(r['correct']),
                                  hits=int(r['hits']), events=int(r['events']), costs=costs))
            comparisons[side] = table
    return json.dumps(out, separators=(',', ':'), allow_nan=False)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    output = ROOT / 'web/review.json'
    content = build()
    if args.check:
        if output.read_text() != content:
            raise SystemExit('Rebuild web/review.json with python tools/panel.py')
        print('PASS: panel data match price archive, model comparisons and stress tables')
    else:
        output.write_text(content)
