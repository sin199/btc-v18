"""Independently check an OKX D5 evaluation packet against original files and browser JS.

Run from the research branch. Nothing in the supplied evidence directory is written.
The fixed verifier separately checks Git object contents and live GitHub activity.
"""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import time

import numpy as np

HERE = Path(__file__).resolve().parent
BASE = 'b0634d78088da6a9b3d7011434e94b03be84aa3c'
LOCK = '7b916127b23a92d71e71f3f926b034397f7d8d2d3e8c0b2719649664142eea9f'
START = int(datetime(2026, 12, 29, 11, 30, tzinfo=timezone.utc).timestamp()) * 1000
STOP = int(datetime(2026, 12, 30, 8, 32, tzinfo=timezone.utc).timestamp()) * 1000
GRID = [START + i * 300_000 for i in range(240)]
TERMS = (30, 45, 60)


def check(value, reason):
    if not value:
        raise ValueError(reason)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def table(path):
    with path.open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def sign(x):
    return (x > 0) - (x < 0)


def times(folder, out, done, github):
    entries = table(out / 'publication.csv')
    check(len(entries) <= 240 and not len(entries) % 5, 'incomplete publication batch')
    if done:
        check(len(entries) == 240, 'incomplete publication grid')
    prior = dict(commit=BASE)
    events, info, spans = set(), {}, []
    service = {}
    current = {}
    if github:
        import proof
        stamp, current = proof.activity()
        service = dict(date_ms=stamp, confirmed_batches=0, confirmed_issues=0, unmatched=[])
    for offset in range(0, len(entries), 5):
        k = offset // 5 + 1
        ack = read(folder / 'acks' / f'{k:03}.json')
        manifest = read(folder / 'batches' / f'{k:03}.json')
        check(ack['batch'] == manifest['batch'] == k and manifest['previous'] == prior
              and manifest['lock'] == LOCK, 'broken receipt chain')
        event = current.get((prior['commit'], ack['commit']))
        if github:
            if event:
                service['confirmed_batches'] += 1
                service['confirmed_issues'] += ack['count']
            else:
                service['unmatched'].append(k)
        published = 0
        for j, claim in enumerate(manifest['forecasts']):
            bar, row = GRID[offset+j], entries[offset+j]
            check(claim['bar'] == int(row['bar']) == bar and int(row['batch']) == k and
                  row['commit'] == ack['commit'] and row['previous'] == prior['commit'],
                  f'manifest order {k}')
            original = folder / 'issues' / f'okx-{bar}.json'
            if claim.get('missing'):
                check(row['status'] == 'missed' and not original.exists(), 'guess after a miss')
                continue
            published += 1
            raw = read(original)
            issued = raw['issued']
            check(claim['sha256'] == row['sha256'] == digest(original) and
                  issued == claim['issued'] == int(row['issued']) and
                  raw['price'] == claim['price'] and row['status'] == 'issued' and
                  all(claim[m] == raw[m]['directions'] for m in ('d1','d5')), 'receipt binding')
            due = issued + 1_800_000
            stamp = int(row['activity_ms']) if row['activity_ms'] else None
            if event:
                check((stamp, row['activity_id']) == (event[0], str(event[1])),
                      'publication disagrees with current GitHub activity')
            if 'activity_ms' in ack:
                check(ack['activity_ms'] == stamp and str(ack['activity_id']) == row['activity_id'],
                      'changed push event')
            early = stamp is not None and issued <= stamp+999 < due
            if stamp is not None:
                check(row['activity_id'] and stamp % 1000 == 0 and
                      int(row['server_lead_ms']) == due-stamp-999, 'server lead')
                events.add(row['activity_id'])
                spans.append(due-stamp-999)
            check(int(row['published_early']) == early and int(row['due30']) == due and
                  int(row['confirmed']) == ack['confirmed_ms'] >= issued and
                  int(row['committed']) == ack['git_ms'] >= issued-999, 'receipt times')
            info[bar] = early
        check(len(manifest['forecasts']) == 5 and published == ack['count'], 'incorrect batch size')
        prior = ack
    details = dict(batches=len(entries)//5, slots=len(entries), events=len(events),
                   covered=len(info), timed=len(spans), early=sum(info.values()),
                   min_lead_ms=min(spans, default=None), last_commit=prior['commit'], github=service)
    return info, details


def confirm(q, due):
    check(q['trade_id'] == q['previous_trade_id'] + 1 and q['previous_t'] < due <= q['t']
          <= due+15_000 and q['t'] <= q['received'] <= q['cross_received']
          and q['price'] > 0 and q['previous_price'] > 0, 'non-adjacent or late trade')


def cross(pages, path, quote, end):
    evidence = pages.pop(path.stem, None) if end else pages.pop(path.stem+'-0', None)
    if evidence is None:
        return None
    check(evidence['sha256'] == digest(path), 'wrong extra page linked')
    page = evidence['page']
    ticks = page['ticks']
    check(page['after'] == quote['trade_id']+4 and page['limit'] == 8 and 1 <= len(ticks) <= 8
          and all(i < page['after'] and t <= page['received'] and p > 0 for i,t,p in ticks)
          and all(a[0]+1 == b[0] and a[1] <= b[1] for a,b in zip(ticks,ticks[1:])),
          'non-consecutive ID history')
    for prefix in (('', 'previous_') if end else ('',)):
        check([quote[prefix+key] for key in ('trade_id','t','price')] in ticks, 'trade absent')
    return evidence


def range95(rows):
    # Sum each possible two-hour block once. Then draw 10 block totals at a time.
    v = [(int(x['d5'])-int(x['d1']), 1) if x else (0, 0) for x in rows]
    check(len(v) == 240, 'incorrect block population')
    sums = np.array([[sum(z) for z in zip(*(v+v)[i:i+24])] for i in range(240)])
    generator = np.random.Generator(np.random.PCG64(2305))
    samples = sums[generator.integers(240, size=(10_000, 10))].sum(axis=1)
    samples = samples[samples[:, 1] > 0]
    if not len(samples):
        return None
    return np.percentile(samples[:, 0] / samples[:, 1], [2.5, 97.5]).tolist()


def tally(left, right, move, hour):
    one, five = left == move, right == move
    return dict(n=1, d1=one, d5=five, changes=left!=right, fixed=five and not one,
                broken=one and not five, flat=move==0, up=move>0, down=move<0,
                trend=hour*move>0, fade=hour*move<0)


def same_metrics(counts, expected, group):
    for key, value in counts.items():
        check(expected[key] == value, f'{group} difference in {key}')
    check(expected['n'] == counts['n'], f'{group} denominator')
    n = counts['n']
    for key, value in [('rate', counts['d5']), ('reference', counts['d1']),
                       ('delta', counts['d5'] - counts['d1'])]:
        check(expected[key] == (value/n if n else None), f'{group} difference in {key}')


def check_values(raw, **fields):
    for key, expected in fields.items():
        current = raw[key]
        if isinstance(expected, float):
            current = float(current)
        else:
            expected = str(expected)
        check(current == expected, f"row {raw['slot']} / {raw['h']}, wrong {key}")


def audit(folder, out, done, github=False):
    check(digest(HERE/'PROSPECT.sha256') == LOCK, 'changed plan lock')
    for line in (HERE/'PROSPECT.sha256').read_text().splitlines():
        key, path = line.split(maxsplit=1)
        check(digest(HERE/path) == key, 'changed plan input '+path)
    early, report = times(folder, out, done, github)
    rows = table(out/'comparison.csv')
    check(len(rows) == 720, 'missing or extra horizon')
    summary = read(out/'summary.json')
    with gzip.open(out/'trade-pages.jsonl.gz','rb') as f:
        items = list(map(json.loads, f))
    pages = {v['key']:v for v in items}
    check(len(pages) == len(items), 'duplicate ID page')
    result = subprocess.check_output(['node', str(HERE/'audit_live.mjs'), str(folder)])
    js = json.loads(result)
    checks = {row['h']:row for row in js['totals']}
    earliest = dict.fromkeys(TERMS, START)
    observed, outcomes, ages, waits = set(), set(), [], []
    lags = []
    stats = {h:Counter() for h in TERMS}
    matched = {h:[None]*240 for h in TERMS}
    groups = ('all', 'separate', 'strong', 'agreement_strong', 'other', 'changed', 'early', 'post')
    counts = {h:{g:Counter() for g in groups} for h in TERMS}
    for i, bar in enumerate(GRID):
        path = folder/'issues'/f'okx-{bar}.json'
        r = read(path) if path.is_file() else None
        if r:
            observed.add(path.name)
            q, t = r['quote'], r['issued']
            check(r['bar'] == bar and r['lock'] == LOCK and bar <= q['t'] <= q['received']
                  <= t <= q['t']+5000 and t < bar+90000 and r['price'] == q['price'] > 0,
                  'invalid reference trade')
            age, wait = t-q['t'], t-bar
            ages.append(age)
            waits.append(wait)
            post = cross(pages, path, q, False)
            if post:
                post = post['open']
                confirm(post, t)
                if q['t'] < t:
                    check(post['previous_trade_id'] >= q['trade_id'], 'post-start order')
            hour = sign(r['bars'][-1][4] - r['bars'][-13][4])
        for j,h in enumerate(TERMS):
            row = rows[3*i+j]
            check_values(row, slot=i+1, t=bar, h=h)
            st = row['status']
            stats[h][st] += 1
            if r is None:
                check(st in (('missed',) if done else ('missed','future')) and not row.get('issued'),
                      'unmatched publication')
                continue
            stats[h]['issued'] += 1
            stats[h]['start_extra'] += int(bool(post))
            due = t + h*60000
            left, right = (r[k]['directions'][j] for k in ('d1','d5'))
            strong = r['d5']['strong'][j]
            agree = strong and left == right
            selected = q['t'] >= earliest[h]
            if selected:
                earliest[h] = due + 15_000
            timely = early.get(bar,False)
            check_values(row, issued=t, quote_t=q['t'], start=q['price'], trade_id=q['trade_id'],
                         age_ms=age, wait_ms=wait, due=due, d1=left, d5=right, trend=hour,
                         strong=strong, same=left==right, consensus=agree, highlight=agree and h!=60,
                         separate=selected, early=timely, start_extra=bool(post))
            result_path = folder/'answers'/f'okx-{bar}-{h}.json'
            if not result_path.is_file():
                check(st in (('missing',) if done else ('missing','pending')), 'unmatched answer')
                continue
            outcomes.add(result_path.name)
            item = read(result_path)
            check(item['horizon'] == h and item['due'] == due and item['sha256'] == digest(path),
                  'unlinked outcome')
            z = item['trade']
            confirm(z, due)
            check(q['trade_id'] <= z['previous_trade_id'] and z['cross_received'] <= STOP,
                  'late retrieval or wrong trade')
            lags.append(z['t'] - due)
            page = cross(pages, result_path, z, True)
            stats[h]['end_extra'] += int(bool(page))
            move = sign(z['price'] - q['price'])
            a = tally(left, right, move, hour)
            check_values(row, status='verified', end=z['price'], end_t=z['t'], end_id=z['trade_id'],
                         actual=move, d1_hit=a['d1'], d5_hit=a['d5'], end_extra=bool(page))
            matched[h][i] = a
            for group, take in [('all', True), ('strong', strong), ('agreement_strong', agree),
                                ('other', not agree), ('separate', selected),
                                ('changed', left != right), ('early', timely)]:
                if take:
                    counts[h][group].update(a)
            if post:
                after = sign(z['price'] - post['price'])
                check_values(row, post_start=post['price'], post_t=post['t'], post_actual=after)
                counts[h]['post'].update(tally(left, right, after, hour))
    check(not pages, 'unused trade checks')
    for key, names in [('issues', observed), ('answers', outcomes)]:
        check({v.name for v in (folder/key).glob('*.json')} == names and js[key] == len(names),
              'extra evidence or browser count mismatch')
    check(js['maxAge'] == max(ages) and js['maxError'] < 1e-7, 'JS model verification')
    for h in TERMS:
        s = summary[str(h)]
        for key in ('issued','verified','missed','missing','future','pending','start_extra','end_extra'):
            check(stats[h][key] == s[key], f'{h} status {key}')
        check(s['issued'] == s['pending'] + s['missing'] + s['verified'] and
              s['issued'] + s['future'] + s['missed'] == 240, 'grid not closed')
        if done:
            check(not s['pending'] and not s['future'] and
                  (time.time()*1000 >= STOP or not s['missing']), 'not yet final')
            check(s['interval'] == range95(matched[h]), 'paired interval')
        if s['verified']:
            for key, value in counts[h].items():
                if key != 'post' or value['n']:
                    same_metrics(value, s[key], str(h)+' '+key)
        browser = checks[h]
        for k in ('d1','d5','fixed','broken','flat','up','down','fade','trend'):
            check(counts[h]['all'][k] == browser[k], f'JS {h} {k}')
        for k, group, field in (('separate','separate','n'), ('separateHits','separate','d5'),
                                ('separateD1','separate','d1'), ('marked','agreement_strong','n'),
                                ('markedHits','agreement_strong','d5')):
            expected = 0 if h == 60 and k.startswith('marked') else counts[h][group][field]
            check(browser[k] == expected, f'JS {h} {k}')
    if done:
        check(time.time()*1000 >= GRID[-1]+3600000 and report['covered']==len(observed),
              'finality or coverage')
    return dict(report, complete=done, root=BASE, lock=LOCK, pages=len(items),
                max_lag_ms=max(lags, default=None), max_issue_ms=max(waits), browser=js)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stream', type=Path)
    p.add_argument('packet', type=Path)
    p.add_argument('--complete', action='store_true')
    p.add_argument('--github', action='store_true', help='compare published time evidence to GitHub activity')
    p.add_argument('--output', type=Path)
    args = p.parse_args()
    item = audit(args.stream, args.packet, args.complete, args.github)
    body = json.dumps(item, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    if args.output:
        with args.output.open('x', encoding='utf-8') as f:
            f.write(body+'\n')
    print(body)
