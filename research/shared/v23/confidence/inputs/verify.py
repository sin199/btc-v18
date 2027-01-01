"""Validate both candle grids and merge committed 24-hour warmup.

Production imports are deliberately isolated from pricing and the scorecard.
Tables contain OHLCV only, with t the UTC close timestamp (ms).
No returns, labels, or candidate statistics are computed.
"""
import gzip
import hashlib
import json
from pathlib import Path

from pull_config import ROOT, MODULE, START, END

OUT = Path(__file__).resolve().parent


def tab(rows):
    return ('t,open,high,low,close,volume\n' +
            ''.join(','.join(map(str, row))+'\n' for row in rows)).encode()


def verified(venue):
    raw = OUT/f'{venue}-raw.json.gz'
    payload = json.loads(gzip.decompress(raw.read_bytes()))
    expected_urls = {url for *_,url in MODULE.pages(venue)}
    assert set(payload) == expected_urls
    grids = {1:[], 5:[]}
    for m, start, end, url in MODULE.pages(venue):
        grids[m].extend(MODULE.page(venue, m, start, end, payload[url]))

    one, five = (sorted(grids[k]) for k in (1,5))
    assert [r[0] for r in one] == list(range(START+60000,END+60000,60000))
    step = 300000
    assert [r[0] for r in five] == list(range(START+step,END+step,step))
    for j,row in enumerate(five):
        group = one[5*j:5*j+5]
        agg = (group[-1][0],group[0][1], max(x[2] for x in group),
               min(x[3] for x in group), group[-1][4], sum(x[5] for x in group))
        assert agg == row, (venue, row[0])

    previous = (ROOT/'t9'/'snapshot'/f'{venue}-5m.csv.gz').read_bytes()
    header,*lines = gzip.decompress(previous).splitlines()
    known = lines[-289:]
    assert [int(l.split(b',', 1)[0]) for l in known]==list(range(START-288*step,START+step,step))
    merged = b'\n'.join([header,*known,*tab(five).splitlines()[1:]])+b'\n'

    def store(label, table):
        path = OUT/f'{venue}-{label}.csv.gz'
        path.write_bytes(gzip.compress(table, mtime=0))
        return path

    files = [raw, store('new-1m', tab(one)), store('new-5m',tab(five)),store('merged-5m',merged)]
    stats = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    stats[f'committed-warmup:{venue}'] = hashlib.sha256(previous).hexdigest()
    print(venue, len(one), len(five), len(known)+len(five),
          'first_scored', START+13*step, 'last_scored', END-13*step)
    return stats


if __name__=='__main__':
    checks = {}
    for market in ['bn','okx']:
        checks.update(verified(market))
    (OUT/'input_digests.json').write_text(json.dumps(checks, indent=2, sort_keys=True)+'\n')
