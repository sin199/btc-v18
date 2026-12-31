"""Verify the sealed V23 report locally. Does not start a watcher or query an exchange."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from collections import Counter
from tempfile import TemporaryDirectory
import csv
import json
import os
import re
import subprocess
import sys

from field_audit import (GRID, LOCK, ROOT, REF, T, TERMS, audit, check_chain, costs,
                         direction_report, eq, fee, git, load, plan_report, require, sign)
from windows import field as stages
from check_strength import check as check_strength

HERE = Path(__file__).resolve().parent
FILES = ('calibration.json', 'candles.json.gz', 'closed.json', 'directions.csv', 'field.json',
         'plans.csv', 'prices.json', 'pushes.json', 'summary.json', 'windows.json')


def manifest(base):
    """A closed list prevents silently dropping a failure table or an unknown artifact."""
    require(not base.is_symlink() and {p.name for p in base.iterdir()} == {*FILES, 'SHA256SUMS'},
            'unexpected evidence file set')
    require(all(not p.is_symlink() and p.is_file() for p in base.iterdir()), 'not a regular file')
    lines = ''.join(sha256((base/name).read_bytes()).hexdigest()+'  '+name+'\n' for name in FILES)
    require(lines.encode() == (base/'SHA256SUMS').read_bytes(), 'artifact digest mismatch')


def pushes(field, closed, receipt):
    """Compare the compact public push excerpt with the recorded parent chain and clocks."""
    batches = field['batches']
    changes = receipt['changes']
    require(receipt['ref'] == 'refs/heads/'+REF
            and len(batches) == closed['batches'] == len(changes)-1, 'wrong branch or push count')
    prior, ids, when = ROOT, set(), 0
    for i, change in enumerate(changes):
        stamp, event = change['timestamp_ms'], change['id']
        require(change['before'] == prior and type(event) is int and event > 0 and event not in ids
                and type(stamp) is int and stamp % 1000 == 0 and when <= stamp <= receipt['date_ms']
                and re.fullmatch('[a-f0-9]{40}', change['after']), 'invalid push link')
        if i < len(batches):
            b = batches[i]
            require((i+1, change['after'], stamp, event) ==
                    (b['batch'], b['commit'], b['push'], b['event']), 'different push receipt')
        else:
            require(change['after'] == field['tip'] and stamp+999 >= closed['closed'],
                    'wrong closure event')
        prior, when = change['after'], stamp
        ids.add(event)


def accounting(field, summary, closed):
    """Recompute denominators, timing, flat prices and net payouts without external libraries."""
    rows = field['observations']
    missing = [r['t'] for r in rows if r.get('missing')]
    observed = [r for r in rows if not r.get('missing')]
    require(field['partial'] is False and field['root'] == closed['root'] == summary['root'] == ROOT
            and closed['lock'] == summary['lock'] == LOCK and field['tip'] == summary['tip']
            and [r['t'] for r in rows] == list(GRID)
            and closed['slots'] == summary['slots'] == len(rows)
            and closed['first'] == summary['first'] == GRID[0]
            and closed['last'] == summary['last'] == GRID[-1]
            and closed['missing_issues'] == missing
            and closed['issued'] == summary['published'] == summary['observed'] == len(observed),
            'missing, repeated or unsealed observations')
    by_batch = Counter(r['batch'] for r in rows)
    pos = GRID[0]
    for index,b in enumerate(field['batches'],1):
        require(1 <= b['n'] <= 5 and b['n'] == by_batch[index] and b['first'] == pos and
                b['last'] == pos+(b['n']-1)*T, 'wrong batch size')
        pos = b['last']+T
    require(pos == GRID[-1]+T, 'unknown batch range')
    for r in rows:
        require(1 <= r['batch'] <= len(field['batches']), 'wrong batch')
        b = field['batches'][r['batch']-1]
        require(b['first'] <= r['t'] <= b['last'], 'wrong batch range')
    for r in observed:
        upper = field['batches'][r['batch']-1]['push']+999
        require(r['t']+5000 <= r['issued'] < r['t']+90000 and
                r['t'] <= r['quoted'] <= r['issued'] <= r['quoted']+5000 and r['issued'] <= upper
                and r['timely'] == (upper < r['issued']+1800000)
                and r['before'] == (upper < r['t']+T), 'wrong receipt clock')
        require([x['h'] for x in r['calls']] == list(TERMS), 'wrong term ordering')
        for x in r['calls']:
            group = ('quiet' if not x['g2'] else 'split' if x['g2']*x['c1'] <= 0 else
                     'select' if x['level'] >= 3 else 'aligned' if x['level'] == 2 else 'weak')
            require(x['level'] in range(5) and x['group'] == group and
                    x['g2'] in (-1,0,1) and x['c1'] in (-1,0,1), 'different selection')
            due = r['issued']+x['h']*60000
            require(x['due'] == due and (x['end'] is None) == (x['end_price'] is None) and
                    (x['end'] is None or due <= x['end'] <= due+15000),
                    'wrong settlement clock')
            truth = sign(x['end_price']-r['price']) if x['end'] is not None and r['timely'] else None
            require(x['truth'] == truth, 'wrong directional label')
    require(summary['timely'] == sum(r['timely'] for r in observed)
            and summary['before_open'] == sum(r['before'] for r in observed)
            and field['time'].get('missing',0) == len(missing)
            and field['time']['observed'] == len(observed) and field['time']['timely'] == summary['timely']
            and field['time']['before_open'] == summary['before_open']
            and field['entries'] == plan_report(field['plans']), 'timing or plan count')
    for j, h in enumerate(TERMS):
        for mode in ('all', 'grid', 'nonoverlap'):
            subset = []
            for r in observed:
                if mode == 'grid' and (r['t']-GRID[0]) % (60000*h):
                    continue
                if mode == 'nonoverlap' and subset and r['issued'] < subset[-1]['calls'][j]['due']:
                    continue
                subset.append(r)
            result = summary['directions'][str(h)][mode]
            require(len(subset) == result['observations'] and
                    sum(r['calls'][j]['truth'] is not None for r in subset) == result['settled'],
                    'incorrect reported coverage')
            for group in ('g2', 'select'):
                calls = [(r, r['calls'][j]) for r in subset if r['calls'][j]['g2'] and
                         (group == 'g2' or r['calls'][j]['group'] == 'select')]
                settled = [(r,x) for r,x in calls if x['truth'] is not None]
                hits = sum(x['truth'] == x['g2'] for _,x in settled)
                net = costs([fee(x['g2'],r['price'],x['end_price']) for r,x in settled])
                reported = result[group]
                require((len(calls),len(settled),hits) ==
                        (reported['calls'],reported['n'],reported['hits']) and
                        dict(**net, same_g2=hits, flat=sum(x['truth']==0 for _,x in settled))
                        == field['directions'][str(h)][mode][group], 'incorrect hits or net returns')


def tables(base, field, summary):
    """Tie each exported record to the slot, signed quote, batch and proven expiry."""
    with (base/'directions.csv').open(encoding='utf8', newline='') as f:
        rows = list(csv.DictReader(f))
    index = {(int(row['t']), int(row['h'])): row for row in rows}
    require(len(rows) == len(index) == summary['observed']*len(TERMS), 'invalid CSV coverage')
    for r in field['observations']:
        if r.get('missing'):
            continue
        batch = field['batches'][r['batch']-1]
        shared = dict(t=r['t'], issued=r['issued'], price=r['price'], trade_id=r['trade'],
                      batch=r['batch'], commit=batch['commit'], push=batch['push'],
                      before_open=r['before'], in_time=r['timely'])
        for c in r['calls']:
            raw = index.pop((r['t'], c['h']), None)
            require(raw is not None and set(raw) == set(shared) | set(c), 'invalid direction columns')
            eq(dict(**shared, **c), raw, 'direction CSV')
    require(not index, 'extra direction record')
    with (base/'plans.csv').open(encoding='utf8', newline='') as f:
        plans = list(csv.DictReader(f))
    require(len(field['plans']) == len(plans) == len(summary['plans']), 'invalid plan count')
    for plan, raw, expected in zip(field['plans'], plans, summary['plans'], strict=True):
        eq(plan, expected, 'plan summary')
        eq(plan, raw, 'plan CSV')
    for j, h in enumerate(TERMS):
        calls = [r['calls'][j] for r in field['observations'] if not r.get('missing')]
        for group, counts in direction_report(calls).items():
            eq(counts, summary['directions'][str(h)]['all'][group], 'direction summary '+group)


def verify_files(base, source=None):
    manifest(base)
    field = load(base/'field.json')
    closed = load(base/'closed.json')
    summary = load(base/'summary.json')
    pushes(field, closed, load(base/'pushes.json'))
    accounting(field, summary, closed)
    tables(base, field, summary)
    tested, _, _ = check_strength(field['observations'], load(base/'candles.json.gz')['bars'], source)
    require(tested == len(TERMS)*summary['observed'], 'rank verification incomplete')
    require(stages(field) == load(base/'windows.json'), 'different admission counts')
    for name in ('calibration.json','prices.json'):
        require(load(base/name)['tip'] == field['tip'], 'unrelated report '+name)
    return field, summary


def check_source(source, base, field, summary):
    """Verify blobs, frozen scripts, JS decisions, accounting and cached tape against the checkout."""
    from capture import encoded, save_once
    from field_prices import check as check_prices
    from calibration import field as calibration

    os.environ.update(GIT_OPTIONAL_LOCKS='0', GIT_NO_LAZY_FETCH='1', GIT_TERMINAL_PROMPT='0',
                      GIT_NO_REPLACE_OBJECTS='1')
    check_chain(source, summary)
    require((base/'closed.json').read_bytes() == (source/'stream/closed.json').read_bytes(),
            'different closure bytes')
    subprocess.run(['sha256sum','--check','--quiet','OBSERVE.sha256'], cwd=source, check=True)
    with TemporaryDirectory() as tmp:
        replay = Path(tmp)/'replay'
        subprocess.run([sys.executable, '-B', 'stream_check.py', ROOT, '--complete', '--replay',
                        '--out', str(replay)], cwd=source, check=True)
        for name in ('summary.json','directions.csv','plans.csv'):
            data = (replay/name).read_bytes()
            if name.endswith('.csv'):
                data = data.replace(b'\r\n',b'\n')
            require(data == (base/name).read_bytes(), 'replay mismatch '+name)
        require(encoded(audit(source, replay)) == (base/'field.json').read_bytes(), 'field audit mismatch')
        require(encoded(calibration(replay)) == (base/'calibration.json').read_bytes(), 'band mismatch')
        cache = Path(tmp)/'cache'
        cache.mkdir()
        (cache/'candles.json.gz').write_bytes((base/'candles.json.gz').read_bytes())
        checks = load(base/'prices.json')
        require([p['t'] for p in checks['observations']] ==
                [r['t'] for r in field['observations'] if not r.get('missing')], 'wrong trades')
        for p in checks['observations']:
            save_once(cache/(str(p['t'])+'.json'), p)
        rebuilt = check_prices(field, source, cache, offline=True)
        require(encoded(rebuilt) == (base/'prices.json').read_bytes(), 'price comparison changed')
    require(git(source,'rev-parse','HEAD') == field['tip'] and not git(source,'status','--porcelain'),
            'evidence checkout changed')


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, help='confidence directory of the full evidence checkout')
    args = parser.parse_args()
    base = HERE/'new-window'
    source = args.evidence.resolve() if args.evidence else None
    field, summary = verify_files(base, source)
    if source:
        check_source(source, base, field, summary)
    print('Verified', summary['observed'], 'of', len(GRID), 'slots at', summary['tip'],
          'with source replay' if args.evidence else 'from archived reports')


if __name__ == '__main__':
    main()
