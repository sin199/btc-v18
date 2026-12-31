"""Count opportunities on fixed, non-overlapping clocks. Never produces or changes a call."""
import argparse
import csv
import gzip
import hashlib
import io
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEP, DAY, WINDOW = 300000, 86400000, 240
START = 1765843200000  # 2025-12-16 00:00 UTC, first historical bar opens
FIELD = 1798650000000  # first scheduled field close
HASHES = {
    'rows.csv.gz': 'c75216143fc5d5dbcde18a4e318385aa3d7f3336f0766c714715a1dc956796c8',
    'p98.csv': '5e69c07dd77cce7f61a28efd23b2e2504cf95139365c0df257f74b022f1e8fdf',
    'summary.json': 'c708a141eb1ae533b3f9268b9afe803c2decbbafbd17f6138741000314cf3cbb'
}
CHAIN = ('observed', 'strong', 'aligned', 'spaced', 'quota', 'admitted', 'filled', 'won')
SPLIT = ('strength', 'alignment', 'spacing', 'quota', 'guard', 'admitted')
COUNTS = ('selected', 'admitted', 'filled', 'won')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def stamp(t):
    return datetime.fromtimestamp(t / 1000, timezone.utc).strftime('%Y-%m-%d')


def stages(records, plans):
    """records hold (signed 30, signed 45, rank30, G2 side, selected, first decision)."""
    totals, gates, terminal = Counter(), Counter(), Counter()
    used = set()
    per_tick = {}
    for t, (s, a, level, shown, picked, reason) in records.items():
        require(reason in SPLIT and level in range(5) and s in (-1, 0, 1) and
                a in (-1, 0, 1) and shown in (-1, 0, 1), 'unknown call')
        require(picked == (level >= 3 and shown * s > 0), 'selection mismatch')
        rank = SPLIT.index(reason)
        require((rank >= 1) == (level == 4) and (rank >= 2) == (level == 4 and s*a > 0),
                'strength or alignment mismatch')
        if rank >= 4:
            require((reason == 'admitted') == (s*shown > 0), 'G2 gate mismatch')
        gates[reason] += 1
        for step in CHAIN[:rank+1]:
            totals[step] += 1
        totals['selected'] += int(picked)
        if reason == 'guard':
            totals['no_g2' if not shown else 'opposite_g2'] += 1
        admitted = reason == 'admitted'
        filled = won = False
        if admitted:
            require(t in plans and plans[t]['side'] == shown and picked, 'missing or inconsistent plan')
            p = plans[t]
            used.add(t)
            terminal[p['status']] += 1
            filled = p['status'] == 'filled'
            require(filled == (p.get('net') is not None), 'costed path mismatch')
            won = filled and p['net'] > 0
            totals['filled'] += int(filled)
            totals['won'] += int(won)
        per_tick[t] = (picked, admitted, filled, won)
    require(set(plans) == used, 'unmatched plan')
    require(all(totals[x] >= totals[y] for x,y in zip(CHAIN, CHAIN[1:])), 'inverted counts')
    require(totals['no_g2'] + totals['opposite_g2'] == gates['guard'], 'G2 disaggregation')
    return dict(passed={k: totals[k] for k in CHAIN + ('selected', 'no_g2', 'opposite_g2')},
                first={k: gates[k] for k in SPLIT}, results=dict(terminal)), per_tick


def windows(ticks, start=START, days=365):
    """Never bridge a 12-slot training boundary or replace an absent interval with zero calls."""
    rows = []
    for d in range(days-1):
        t = start + d*DAY + 17*3600000
        positions = range(t, t + WINDOW*STEP, STEP)
        present = [ticks[u] for u in positions if u in ticks]
        row = dict(date=stamp(t), present=len(present), complete=len(present) == WINDOW)
        if row['complete']:
            row.update({k: sum(values) for k, values in zip(COUNTS, zip(*present))})
        rows.append(row)
    good = [r for r in rows if r['complete']]
    dist = {}
    for key in COUNTS:
        bucket = Counter(min(r[key], 4) for r in good)
        dist[key] = [bucket[i] for i in range(5)]
        require(sum(dist[key]) == len(good), 'histogram mismatch')
    return dict(n=len(rows), complete=len(good), bins=dist, rows=rows)


def archive():
    folder = HERE / 'results/okx-year'
    raw = {name: (folder / name).read_bytes() for name in HASHES}
    for key, digest in HASHES.items():
        require(hashlib.sha256(raw[key]).hexdigest() == digest, 'changed source '+key)
    table = csv.DictReader(io.StringIO(gzip.decompress(raw['rows.csv.gz']).decode()))
    plans = {}
    for row in csv.DictReader(io.StringIO(raw['p98.csv'].decode())):
        t = int(row['t'])
        require(t not in plans, 'duplicate plan')
        plans[t] = dict(side=int(row['side']), status=row['status'],
                        net=float(row['net']) if row['net'] else None)
    calls = {}
    raw_slots = set()
    day_slots = Counter()
    for row in table:
        t, fit = int(row['t']), int(row['fit_end'])
        s, a = (float(row['score_'+h]) for h in ('30', '45'))
        sign = lambda x: (x > 0) - (x < 0)
        level, code = int(row['bin_30']), int(row['entry_gate'])
        require(t not in calls and t % STEP == 0 and fit < t and
                START < t <= START + 365*DAY and code in range(5), 'entry chronology')
        reason = SPLIT[code+1] if code else ('strength' if level < 4 else 'alignment')
        calls[t] = (sign(s), sign(a), level, int(row['g2_30']), row['group_30']=='select', reason)
        if code:
            # Do not infer pre-fold marks from an earlier fold with different fitted weights.
            if t - fit >= 12*STEP:
                prev = range(t-11*STEP, t, STEP)
                require(all(u in calls for u in prev), 'unexpected gap before decision')
                require((code == 1) == any(u in raw_slots for u in prev), 'spacing mismatch')
            raw_slots.add(t)
            if code >= 2:
                d = (t-STEP)//DAY
                day_slots[d] += 1
                require((code == 2) == (day_slots[d] > 3), 'quota mismatch')
    result, ticks = stages(calls, plans)
    summary = json.loads(raw['summary.json'])
    p, e = result['passed'], summary['entries']['p98']
    require(p['observed'] == summary['n'] == 104976 and
            p['selected'] == summary['directions']['30']['all']['select']['n'] and
            (p['admitted'], p['filled'], p['won']) == (e['issues'], e['fills'], e['wins']),
            'published historical denominator mismatch')
    result['windows'] = windows(ticks)
    result['sources'] = HASHES
    return result


def field(data):
    require(data['partial'] is False and data['root']=='3d63d9654854da9095491b991b1cbcef3ff19258',
            'use only a sealed C1 window')
    days = data['observations']
    require([r['t'] for r in days] == list(range(FIELD, FIELD+WINDOW*STEP, STEP)), 'field clock')
    visible = {r['t']:r for r in days if not r.get('missing')}
    records, plans = {}, {}
    for t,r in visible.items():
        x, y, z = r['calls']
        require([x['h'], y['h'], z['h']] == [30,45,60], 'wrong term order')
        records[t] = (x['c1'], y['c1'], x['level'], x['g2'], x['group']=='select', r['tag'])
    for plan in data['plans']:
        if plan['model'] != 'c1':
            continue
        t = plan['t']
        require(t in visible and t not in plans, 'invalid field plan')
        require(visible[t]['before'] == (plan['status']!='unproven'), 'plan timing')
        plans[t] = plan
    result, _ = stages(records, plans)
    p, e = result['passed'], data['entries']['c1']
    require((p['admitted'], p['filled'], p['won']) == (e['n'],e['net']['n'],e['net']['wins']),
            'field outcome mismatch')
    result.update(missing=WINDOW-len(visible), timely=sum(r['timely'] for r in visible.values()),
                  plans_before_open=sum(visible[t]['before'] for t in plans), tip=data['tip'])
    return result


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    p.add_argument('--field', type=Path)
    args = p.parse_args()
    data = field(json.loads(args.field.read_bytes())) if args.field else archive()
    with args.output.open('x', encoding='utf8') as f:
        json.dump(data, f, sort_keys=True, separators=(',', ':'), allow_nan=False)
        f.write('\n')
    print(data['passed'], data['first'], data['results'])
    if 'windows' in data:
        w = data['windows']
        print('complete', w['complete'], 'of', w['n'], w['bins'])


if __name__ == '__main__':
    run()
