"""Offline verification of rapid quote coverage. Standard library. No signals or orders."""
from pathlib import Path
import json
import gzip
import math
import statistics as stats

ROOT = Path(__file__).resolve().parent


def require(ok):
    if not ok:
        raise ValueError('Invalid watch observation')


def extract(name):
    path = ROOT / name
    raw = gzip.decompress(path.with_suffix(path.suffix+'.gz').read_bytes()) if not path.exists() else path.read_bytes()
    return [json.loads(line) for line in raw.splitlines()]


def run():
    reference = extract('cadence-v7.ndjson')
    require([x['i'] for x in reference] == list(range(240)))
    fails = [r for r in reference if not r['fresh']]
    for x in fails:
        last = reference[x['i'] - 1]['quote']['clock']['deviceClockReceivedAt']
        print('unavailable', x['i']+1, x.get('error'), x['start']-last, x['end']-last, 'ms')
    observed = extract('comparison-100.ndjson')
    meta, pairs = observed[0], observed[1:]
    require(meta['count'] == len(pairs) == 240 and meta['depth'] == 100)
    require([x['i'] for x in pairs] == list(range(240)))
    print('paired sample', meta['start'], max(pairs[-1][k]['finished'] for k in ['old', 'trial']))
    for key in ('old', 'trial'):
        ages, gap = [], []
        prev = None
        requests = fresh = body = inside = complete = covered = changed = 0
        for pair in pairs:
            x = pair[key]
            fresh += x['display']
            for p in x['pages']:
                require(p['path'] == 'time' or p['path'].startswith('trades?instId=BTC-USDT-SWAP&limit='))
                requests += 1
                body += p.get('length', 0)
            if 'error' in x:
                print('quote error', key, pair['i']+1, x['error'])
                continue
            require(all(p['cors'] and p['status']==200 for p in x['pages']))
            ticks = x['ticks']
            require(all(0<t<=x['received'] and x['received']-t<=5000 and price>0 for _,t,price in ticks))
            require(all(b[0]>a[0] and b[1]>=a[1] for a,b in zip(ticks, ticks[1:])))
            q = ticks[-1]
            age = x['end']-q[1]
            require(age == x['age'] and 0<=age<=5000)
            ages.append(age)
            if prev is not None:
                skipped = q[0]-prev[0]
                require(skipped>=0 and skipped==x['gap'])
                new = [t for t in ticks if t[0]>prev[0]]
                require(len(new) == x['covered'] and skipped-len(new) == x['skipped'])
                if skipped > 0:
                    gap.append(skipped)
                    complete += len(new) == skipped
                    covered += len(new)
                    inside += any(t[2]<min(prev[2],q[2]) or t[2]>max(prev[2],q[2]) for t in new)
                    changed += 1
            prev = q
        print(key, dict(fresh=fresh, quotes=len(ages), requests=requests, json_bytes=body,
                        median_age_ms=stats.median(ages), p95_ms=sorted(ages)[math.ceil(.95*len(ages))-1],
                        max_ms=max(ages), updates=changed, complete=complete, seen=covered,
                        id_range=sum(gap), outside_endpoints=inside))


if __name__=='__main__':
    run()
