"""Generate one offline, data-checked Chinese brief. No exchange or account access."""
import argparse
import csv
from datetime import datetime
import gzip
from html import escape
import json
from math import isclose
from pathlib import Path
from statistics import fmean
import sys
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
W9 = "w09-diagnosis/results/"
W13 = "w13-nyflow/results/"


def read(name):
    path = HERE.parent / name
    opener = gzip.open if name.endswith('.gz') else open
    with opener(path, 'rt', encoding='utf-8-sig', newline='') as f:
        yield from csv.DictReader(f)


def one(name, **where):
    row, = (r for r in read(name) if all(r[k] == str(v) for k, v in where.items()))
    return row


def check(test, detail):
    if not test:
        raise ValueError(detail)


def close(x, reported):
    check(isclose(x, float(reported), abs_tol=1e-7, rel_tol=1e-9), (x, reported))


def parse(row):
    t = int(datetime.fromisoformat(row['utc']).timestamp())
    side = int(row['side'])
    entry, finish = map(float, (row['entry'], row['finish']))
    check(side in (1, -1) and entry > 0 and finish > 0 and t % 300 == 0, row)
    a, b = entry * (1 + side * .0002), finish * (1 - side * .0002)
    gross = side * 10000 * (finish - entry) / entry
    net = (side * 10000 * (b - a) - 5 * (a + b)) / entry
    close(gross, row['gross'])
    close(net, row['net_bp'])
    check((gross > 0) == (row['correct'] in ('True', '1.0', '1')), row)
    hit = 2 if row['early'] == 'True' else int(row['hit'] == 'True')
    check(not hit or row['hit'] == 'True', row)
    return [t, side, entry, finish, hit], gross, net


def build_data():
    panels = {}
    for name, rule in [('clean', 'Clean'), ('archive', 'Archive'), ('flow', 'Absorb')]:
        flow = name == 'flow'
        folder = W13 if flow else W9
        where = dict(period='recent', method=rule, lag_min='5') if flow else dict(period='main', policy=rule)
        groups = {'bn': [], 'okx': []}
        for r in read(folder + ('alerts.csv.gz' if flow else 'calls.csv.gz')):
            if all(r[k] == v for k, v in where.items()):
                groups[r['venue']].append(parse(r))
        panels[name] = {}
        for venue, items in groups.items():
            items.sort()
            check(len(items) == len({item[0][0] for item in items}), 'duplicate signal')
            data = {'rows': [item[0] for item in items]}
            for side in (0, 1, -1):
                part = [item for item in items if not side or item[0][1] == side]
                report = one(folder + 'summary.csv', venue=venue, side=side, **where)
                hits = sum(x[0][4] > 0 for x in part)
                early = sum(x[0][4] == 2 for x in part)
                for key, value in dict(sent=len(part), hits=hits, early=early, unmatched=len(part)-hits,
                                       accuracy=fmean(x[1] > 0 for x in part),
                                       positive=fmean(x[2] > 0 for x in part),
                                       gross_bp=fmean(x[1] for x in part), net_bp=fmean(x[2] for x in part)).items():
                    close(value, report[key])
                if not side:
                    data['events'] = int(report['events'])
                    close(hits/data['events'], report['recall'])
                    close(1-hits/data['events'], report['miss_rate'])
                    close(1-hits/len(part), report['false_rate'])
                    if flow and venue == 'okx':
                        close(14, report['funding_unknown'])
                    print(name, venue, len(part), sum(x[1] > 0 for x in part), sum(x[2] > 0 for x in part),
                          hits, early, round(float(report['net_bp']), 4))
            if not flow:
                def comparison(p, code):
                    return int(one(W9+'summary.csv', venue=venue, policy=code, period=p, side=0)['early'])
                data['prev'] = comparison('main', 'Price'+rule)
                data['older'] = [comparison('prior', q) for q in ('Price'+rule, rule)]
                tail = one(W9+'summary.csv', venue=venue, policy='Archive', period='tail', side=0)
                check((tail['sent'], tail['events']) == ('0', '11'), tail)
            panels[name][venue] = data
    for v, count in [('bn', 128), ('okx', 129)]:
        row = one('w12-nyopen/results/timing.csv', venue=v, period='recent', variant='archive', group='work')
        close(count, row['count09'])
        close(261, row['n'])
        close(24, round(100*float(row['control'])))
    old = one(W13+'summary.csv', period='early', venue='bn', side=0, lag_min=5, method='Absorb')
    close(-15.35, round(float(old['net_bp']), 2))
    diff = one('w13-nyflow/attribution/totals.csv', lag_min=5)
    check(diff['different'] == diff['cause_flow_only'] == '89', diff)
    for venue, trade in [('binance', -7.55), ('bybit', 7.54)]:
        s = one('v21-funding/results/summary.csv', period=venue, model='Signal')
        close(trade, round(float(s['trade_bp']), 2))
        if venue == 'bybit':
            close(-18.04, round(float(s['ex_top3']), 2))
    return panels


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--dashboard-stdin', action='store_true')
    args = parser.parse_args()
    link = ''
    if args.dashboard_stdin:
        raw = sys.stdin.readline().strip()
        url = urlsplit(raw)
        check(url.scheme == 'https' and url.hostname and url.hostname.endswith('.chatgpt.site')
              and url.netloc == url.hostname and url.path in ('', '/') and not url.query and not url.fragment, 'site origin')
        link = '<a class="launch" rel="noreferrer" target="_blank" href="' + escape(raw) + '">打开 V19 模拟看板 ↗</a>'
    data = json.dumps(build_data(), allow_nan=False, separators=(',', ':'))
    html = (HERE/'template.html').read_text()
    for marker, body in [('@@SCRIPT@@', (HERE/'brief.js').read_text()), ('@@LINK@@', link), ('@@DATA@@', data)]:
        check(html.count(marker) == 1, marker)
        html = html.replace(marker, body)
    args.output.write_text(html, encoding='utf-8')


if __name__ == '__main__':
    main()
