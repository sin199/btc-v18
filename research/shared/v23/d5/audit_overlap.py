"""Post-study consistency and shared-endpoint counts. Read-only, no model scoring.

Run after review_session.py. Read only outcomes included in the supplied packet.
No market queries, bar completion, deduplication of the scoring sample or refits.
"""
from collections import Counter, defaultdict
import argparse
import csv
import gzip
import json
from pathlib import Path

STEP = 300_000


def remember(records, key, value):
    if records.setdefault(key, value) != value:
        raise ValueError(f'inconsistent observations of {key}')


def check_ticks(ticks, bars):
    last = -1
    checked = 0
    for ident, (stamp, price) in sorted(ticks.items()):
        if stamp < last or not price > 0:
            raise ValueError(f'invalid tick order or price at {ident}')
        last = stamp
        # Bars here use close timestamps. An exact boundary tick opens the next bar.
        bar = bars.get((stamp // STEP + 1) * STEP)
        if bar is not None:
            if not bar[3] <= price <= bar[2]:
                raise ValueError(f'tick {ident} outside its five-minute range')
            checked += 1
    return checked


def audit(stream, packet):
    bars, ticks, opened = {}, {}, set()
    endpoints = defaultdict(set)
    terms = Counter()
    highlights = defaultdict(list)
    seen_rows = set()

    def add_quote(q, paired):
        for prefix in (('', 'previous_') if paired else ('',)):
            remember(ticks, q[prefix+'trade_id'], (q[prefix+'t'], q[prefix+'price']))

    with (packet/'comparison.csv').open(newline='') as f:
        for row in csv.DictReader(f):
            bar, h = int(row['t']), int(row['h'])
            if (bar, h) in seen_rows or h not in (30, 45, 60):
                raise ValueError('duplicate row or unknown horizon')
            seen_rows.add((bar, h))
            if not row['issued']:
                continue
            if bar not in opened:
                issue = json.loads((stream/'issues'/f'okx-{bar}.json').read_bytes())
                if len(issue['bars']) != 289:
                    raise ValueError(f'wrong input length at {bar}')
                for n, values in enumerate(issue['bars']):
                    if values[0] != bar + STEP * (n-288):
                        raise ValueError(f'wrong bar grid at {bar}')
                    remember(bars, values[0], values)
                add_quote(issue['quote'], False)
                opened.add(bar)
            if row['status'] != 'verified':
                continue
            answer = json.loads((stream/'answers'/f'okx-{bar}-{h}.json').read_bytes())
            q = answer['trade']
            add_quote(q, True)
            ident = q['trade_id']
            if int(row['end_id']) != ident or h in endpoints[ident]:
                raise ValueError(f'wrong or repeated same-horizon endpoint {ident}')
            endpoints[ident].add(h)
            terms[h] += 1
            if row['highlight'] == 'True':
                if row['same'] != 'True' or row['d5_hit'] != row['d1_hit']:
                    raise ValueError('highlight with different decisions')
                highlights[h].append(row)

    with gzip.open(packet/'trade-pages.jsonl.gz', 'rb') as f:
        for line in f:
            record = json.loads(line)
            for ident, stamp, price in record['page']['ticks']:
                remember(ticks, ident, (stamp, price))
            if record.get('open'):
                add_quote(record['open'], True)

    checked = check_ticks(ticks, bars)
    multiplicities = Counter(map(len, endpoints.values()))
    subset = {}
    for h, marked in highlights.items():
        thinned = [r for r in marked if r['separate'] == 'True']
        subset[h] = dict(marked=len(marked), covered_two_hour_blocks=len({
            (int(r['slot'])-1)//24 for r in marked
        }), separate=len(thinned), separate_hits=sum(r['d1_hit'] == 'True' for r in thinned))
    return dict(issues=len(opened), bar_rows=289*len(opened), distinct_bars=len(bars),
                unique_trade_ids=len(ticks), checked_against_bar=checked,
                no_closed_bar=len(ticks)-checked, counts_by_minutes=dict(terms),
                distinct_end_ids=len(endpoints), end_ids_by_reuse=dict(multiplicities),
                highlight_overlap=subset)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stream', type=Path)
    parser.add_argument('packet', type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.stream, args.packet), indent=2, sort_keys=True))
