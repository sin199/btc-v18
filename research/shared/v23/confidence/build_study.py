"""Turn recorded V23 cases into a read-only, self-contained HTML replay. No external requests."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import struct

HERE = Path(__file__).resolve().parent
V23 = HERE.parent
STEP = 300000
TAGS = ('okx-year', 'okx-hold90', 'okx-recent', 'bn-hold90', 'bn-recent')
HORIZONS = (30, 45, 60)
ANNUAL = {
    'okx': (9, '5c453132c79422a9dd58ff3800177fc7affdaddfd93f758fbc6e97681c538e82'),
    'bn': (10, 'b6459caaea1f3a2dd162b1b13cc083129e080229901d9a81e201bd9b0fa3ee5f')
}
RECENT = {
    'bn': 'e94e43207971d9e8ab25c8970eba767ff9ce38a06e8fe01f3a5e70aaf39402a4',
    'okx': '9657e1db1cc6db2b163f532b467e8d4f65afe5b553689603d2681673dc358f2f'
}


def check(ok, why):
    if not ok:
        raise ValueError(why)


def source(path, expected):
    data = path.read_bytes()
    check(hashlib.sha256(data).hexdigest() == expected, path)
    return data


def candles(venue, recent):
    if recent:
        data = source(V23/'joint-target'/'inputs'/(venue+'.csv.gz'), RECENT[venue])
        rows = [list(map(float, row[:5])) for row in csv.reader(
            gzip.decompress(data).decode().splitlines()[1:])]
        check(len(rows) == 12*288, 'short extension')
    else:
        width, digest = ANNUAL[venue]
        raw = source(V23.parents[1]/('okx.bin' if venue == 'okx' else 'binance.bin'), digest)
        rows = [[r[0]+STEP, *r[1:5]] for r in struct.iter_unpack('<'+str(width)+'d', raw)]
        check(len(rows) == 365*288, 'short archive')
    check(all(t == rows[0][0]+i*STEP and 0 < low <= min(o, c) <= max(o, c) <= high
              for i, (t, o, high, low, c) in enumerate(rows)), 'gap in source candles')
    return {int(row[0]): row[1:] for row in rows}


def records(path):
    with path.open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def load(path):
    return json.loads(path.read_bytes())


def build_case(row, tape):
    t, s = int(row['t']), int(row['side'])
    bars = [tape[t+i*STEP] for i in range(-2, 13)]
    ref = float(row['reference'])
    stop = float(row['stop'])
    opening = float(row['opening'])
    state = row['status']
    close = bars[2][3]
    check(s in (-1, 1) and close == ref and bars[4][0] == opening, 'reference price mismatch')
    check((s*(bars[8][3]-close) > 0) == (row['forecast_hit'] == 'True'), 'forecast mismatch')
    adverse = bars[3][2 if s == 1 else 1]
    status = ('wait_stop' if s*(adverse-stop) <= 1e-8 else 'open_stop' if s*(opening-stop) <= 1e-8
              else 'deviation' if abs(opening-ref) > ref*.0015+1e-8 else 'filled')
    check(state == status, 'unexpected entry status')
    event = dict(t=t, side=s, ref=ref, stop=stop, open=opening, status=state, bars=bars)
    if state == 'filled':
        x = float(row['exit'])
        net = float(row['net'])
        check(math.isclose(net, (10000*s*(x-opening)-7*(x+opening))/opening, abs_tol=1e-6),
              'fee convention mismatch')
        event.update(exit=x, mins=int(float(row['exit_minutes'])), why=row['reason'],
                     target=float(row['target']), net=net)
    return event


def levels(tag):
    """Never substitute another market or period's reference in the replay."""
    rows = HERE/'results'/tag/'rows.csv.gz'
    source_hash = 'd2b3ec84923a218c3df7ce4bcd45f5f1b6b0e16e9ab1db1e902f2e1b2aa4f3b6'
    saved = json.loads(source(HERE/'bands.json', source_hash)).get(tag)
    if saved:
        source(rows, saved['rows_sha256'])
        return {h: saved['scores'][str(h)] for h in HORIZONS}
    counts = {h: {k: dict(hits=0, n=0) for k in ['split', '0', '1', '2', '3', '4']}
              for h in HORIZONS}
    with gzip.open(rows, 'rt') as f:
        for row in csv.DictReader(f):
            for h in HORIZONS:
                side = int(row[f'g2_{h}'])
                if side:
                    key = row[f'bin_{h}'] if side*float(row[f'score_{h}']) > 0 else 'split'
                    counts[h][key]['n'] += 1
                    counts[h][key]['hits'] += side*int(row[f'actual_{h}']) > 0
    return {h: dict(counts=counts[h]) for h in HORIZONS}


def history():
    output = {}
    source_data = {}
    for tag in TAGS:
        venue, period = tag.split('-')
        key = (venue, period == 'recent')
        if key not in source_data:
            source_data[key] = candles(*key)
        tape = source_data[key]
        folder = HERE/'results'/tag
        r = load(folder/'summary.json')
        check(r['venue'] == venue and r['period'] == period and r['gate'] == 'p98', 'cohort mismatch')
        q = load(HERE/'q1results'/tag/'summary.json')
        cases = [build_case(row, tape) for row in records(folder/'p98.csv')]
        check(all(a['t'] < b['t'] for a, b in zip(cases, cases[1:])), 'chronology')
        metrics = r['entries']['p98']
        costed = [row['net'] for row in cases if row['status'] == 'filled']
        check(metrics['issues'] == len(cases) and metrics['fills'] == len(costed) and
              metrics['wins'] == sum(n > 0 for n in costed) and
              abs(metrics['net']-sum(costed)/len(costed)) < 1e-6, 'published totals changed')
        directions = {}
        bands = levels(tag)
        monthly = records(folder/'months.csv')
        for h in HORIZONS:
            stats = r['directions'][str(h)]
            stat = stats['all']
            months = [[row['month'], *[int(row[k]) for k in ('select_hits', 'select_n',
                       'g2_hits', 'g2_n', 'n')]] for row in monthly if int(row['h']) == h]
            check([sum(x) for x in list(zip(*months))[1:]] == [
                stat['select']['hits'], stat['select']['n'], stat['g2']['hits'],
                stat['g2']['n'], r['n']], 'monthly totals changed')
            for key, keys in [('split', ['split']), ('weak', ['0','1']), ('aligned', ['2']),
                              ('select', ['3','4'])]:
                for name in ('hits', 'n'):
                    check(sum(bands[h]['counts'][k][name] for k in keys) == stat[key][name],
                          'inconsistent confidence bands')
            directions[h] = dict(groups=stat, sparse=stats['sparse']['select'], months=months,
                                 bands=bands[h])
        output[tag] = dict(first=r['first'], last=r['last'], count=r['n'], calls=directions,
                           entry=metrics, cases=cases, original=r['entries'].get('original'), q1=q['q1'])
    return output


def build(dest):
    data = dict(history=history(), proof=None)
    annual = load(HERE/'impact/metrics.json')['year']
    a = annual['direction']['selected']['both']
    b = data['history']['okx-year']['calls'][30]['groups']['select']
    check((a['n'], a['right']) == (b['n'], b['hits']), 'different amplitude cohort')
    data['amplitude'] = dict(selected=a, daily=annual['direction']['first_each_day']['both'],
                             minute=annual['trades']['aggregates']['minute'],
                             later=annual['trades']['aggregates']['later'])
    encoded = json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    template = (HERE/'study.template.html').read_text()
    check(template.count('@@EVIDENCE@@') == 1, 'missing template insert point')
    doc = template.replace('@@EVIDENCE@@', encoded.replace('<', r'\u003c'))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(doc, encoding='utf-8')
    print('built', dest.name, len(doc.encode()), 'bytes', sum(len(x['cases']) for x in data['history'].values()),
          'historical case displays')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dest', type=Path)
    args = p.parse_args()
    build(args.dest)
