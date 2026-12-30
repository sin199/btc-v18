"""Independent C1 execution and denominator checks. No imports from any scoring module."""
from argparse import ArgumentParser
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import csv
import gzip
import hashlib
import io
import json
import math
import numpy as np

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[2]
M, STEP, D, EPS = 60000, 300000, 86400000, 1e-8
HASHES = {
    'annual': '5c453132c79422a9dd58ff3800177fc7affdaddfd93f758fbc6e97681c538e82',
    'minute': '6abd819253fd2d5c85457aafa6b66f27b4aa8b85c7d47bc51e588a95aec1c7f8',
    'extension': '9657e1db1cc6db2b163f532b467e8d4f65afe5b553689603d2681673dc358f2f',
    'funding': '2faef09e87bb366c938172faae1097036421270bf8bf001ef318e2bbb7d53a22',
    'rows': 'c75216143fc5d5dbcde18a4e318385aa3d7f3336f0766c714715a1dc956796c8',
    'year': '5e69c07dd77cce7f61a28efd23b2e2504cf95139365c0df257f74b022f1e8fdf',
    'hold90': '314f2214178218311f0e74ec5a6adbd134c526b04670cbb921e6c31674243595',
    'recent': 'be9854bba15a5db7a92419c927fa831369163ef28492eefcd7ade7a29fa035b0'
}


def require(value, name):
    if not value:
        raise ValueError(name)


def read(file, key):
    raw = file.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == HASHES[key], str(file))
    return raw


def avg(x):
    return float(np.mean(x)) if len(x) else None


def read_cases(tag):
    raw = read(HERE/'results'/('okx-'+tag)/'p98.csv', tag)
    return list(csv.DictReader(io.StringIO(raw.decode())))


def check_direction(tape, candidates):
    """Recompute realized moves and cohort totals from the input archive."""
    data = gzip.decompress(read(HERE/'results/okx-year/rows.csv.gz', 'rows'))
    z = np.genfromtxt(io.BytesIO(data), delimiter=',', names=True,
                      usecols=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 24),
                      dtype='i8,f8,i8,i1,i1,f8,i1,U9,i1,f8,i1', encoding='utf8')
    t, s, p = z['t'], z['g2_30'], z['ref']
    start = int(tape[0, 0])
    i = (t-start)//STEP - 1
    anchors = start+np.arange(12)*30*D
    idx = np.clip((t-1-start)//(30*D), 0, 11)
    ends = np.minimum(anchors[idx]+np.where(idx == 11, 35, 30)*D, start+365*D)
    valid = (t == tape[i, 0]+STEP) & (z['fit_end'] == anchors[idx]) & (z['fit_end'] < t)
    require(np.all(valid & (t <= ends-12*STEP)) and len(t) == 365*288-12*12 and
            np.all(np.diff(t) > 0), 'outside forecast window')
    end = tape[i+6, 4]
    require(np.array_equal(tape[i, 4], p) and np.array_equal(end, z['end_30']) and
            np.array_equal(np.sign(end-p), z['actual_30']), 'direction timestamps')
    group = np.select([s == 0, s*z['score_30'] <= 0, z['bin_30'] >= 3, z['bin_30'] == 2],
                      ['quiet', 'split', 'select', 'aligned'], default='weak')
    require(np.array_equal(group, z['group_30']) and np.isin(s, (-1, 0, 1)).all(), 'classification')
    gate = z['entry_gate'] == 4
    chosen = group == 'select'
    require(np.all(~gate | (chosen & (z['bin_30'] == 4))) and
            list(zip(t[gate], s[gate])) == [(int(a['t']), int(a['side'])) for a in candidates],
            'replayed entry population')
    days = (t-STEP)//D
    selected = np.flatnonzero(chosen)
    first = selected[np.unique(days[selected], return_index=True)[1]]
    daily = np.isin(t, t[first])
    gross, cost = s*(end-p)*10000/p, 7*(1+end/p)
    net = gross-cost
    masks = {'selected': chosen, 'all_g2': s != 0, 'not_selected': (s != 0) & ~chosen,
             'candidates': gate, 'first_each_day': daily}
    months = (t-STEP).astype('datetime64[ms]').astype('datetime64[M]')
    output = {}
    for key, mask in masks.items():
        stats = {}
        for direction, filt in (('both', mask), ('up', mask & (s > 0)), ('down', mask & (s < 0))):
            direction_ok = gross[filt] > 0
            stats[direction] = dict(n=int(filt.sum()), right=int(direction_ok.sum()),
                positive=int((net[filt] > 0).sum()), flat=int((end[filt] == p[filt]).sum()),
                gross_bp=avg(gross[filt]), abs_median=float(np.median(abs(gross[filt]))),
                net_bp=avg(net[filt]), mean_right_bp=avg(gross[filt][direction_ok]),
                mean_wrong_bp=avg(gross[filt][~direction_ok]))
        output[key] = stats
    output['monthly'] = {}
    for date in np.unique(months):
        span = months == date
        keep, all_g = chosen & span, (s != 0) & span
        output['monthly'][str(date)] = dict(slots=int(span.sum()), n=int(keep.sum()),
            hits=int((gross[keep] > 0).sum()), g2_n=int(all_g.sum()), g2_hits=int((gross[all_g] > 0).sum()))
    published = json.loads((HERE/'results/okx-year/summary.json').read_bytes())['directions']['30']['all']
    for m, name in [('selected', 'select'), ('all_g2', 'g2'), ('not_selected', 'other')]:
        a, b = output[m]['both'], published[name]
        require((a['n'], a['right'], a['positive'] <= a['right']) == (b['n'], b['hits'], True),
                'denominator disagreement')
    return output


def guard_limit(previous):
    require(previous.shape == (12, 4), 'missing history')
    avg_range = sum((h-l)/c for _, h, l, c in previous)/12
    return min(45, max(15, math.floor(100000*avg_range+.5)/10))


def control(row, previous):
    s, ref = int(row['side']), float(row['reference'])
    require(s in (-1, 1) and previous[-1, 3] == ref, 'reference')
    extreme = min(previous[-3:, 2]) if s == 1 else max(previous[-3:, 1])
    risk = max(.0015, min(.0045, (1-extreme/ref)*s))
    stop = ref*(1-risk*s)
    require(abs(stop-float(row['stop'])) < 1e-7, 'different structural boundary')
    return s, ref, stop, guard_limit(previous)


def path(a, s, ref, stop, limit, delay=5, protection=False):
    """a has OHLC rows starting at T. Compare prices in the signal direction."""
    size = len(a)
    require(a.shape in [(12, 4), (60, 4)] and 60 % size == 0 and s in (-1, 1), 'path shape')
    delta = 60//size
    require(delay in (5, 6) and delay % delta == 0, 'entry clock')
    j = delay//delta
    opening = a[j, 0]
    future = s*a
    bad = np.minimum(future[:, 1], future[:, 2])
    good = np.maximum(future[:, 1], future[:, 2])
    cap = s*stop
    if np.min(bad[:j]) <= cap+EPS:
        return {'state': 'wait_stop'}
    if opening*s <= cap+EPS:
        return {'state': 'open_stop'}
    if protection and (np.min(bad[:5//delta])-s*ref)*10000/ref <= -limit+EPS:
        return {'state': 'guard_touch'}
    if abs(opening-ref) > ref*.0015+EPS:
        return {'state': 'deviation'}
    target = opening*(s+.0045)
    price, reason, end = a[-1, 3], 'expiry', 60
    for n in range(j, size):
        if future[n, 0] <= cap+EPS:
            price, reason, end = a[n, 0], 'gap_stop', n*delta
        elif future[n, 0] >= target-EPS:
            price, reason, end = target*s, 'gap_target', n*delta
        elif bad[n] <= cap+EPS:
            price, reason, end = stop, 'stop', (n+1)*delta
        elif good[n] >= target-EPS:
            price, reason, end = target*s, 'target', (n+1)*delta
        else:
            continue
        break
    gross = (price/opening-1)*s*1e4
    return dict(state='filled', reason=reason, start=delay, end=end, price=float(price),
                entry=float(opening), gross=float(gross), net=float(gross - 7*(1+price/opening)),
                correct=bool((a[(delay+30)//delta-1, 3]-opening)*s > 0))


def checked_minute(m, five):
    if len(m) != 12 or not np.isfinite(m).all():
        return 'missing'
    rows = m.reshape(60, 12)
    n, start, last, o, h, l, c, volume, buy = rows.T[:9]
    if not ((n > 0) & (n % 1 == 0) & (start > 0) & (start % 1 == 0) &
            (last-start+1 == n)).all() or not np.all(last[:-1]+1 == start[1:]):
        return 'trade_ids'
    if not ((l > 0) & (l <= np.minimum(o, c)) & (h >= np.maximum(o, c)) &
            (volume > 0) & (buy >= 0) & (volume >= buy)).all():
        return 'minute_fields'
    agg = np.stack((m[:, 0, 3], m[:, :, 4].max(1), m[:, :, 5].min(1), m[:, -1, 6]), axis=-1)
    if not np.array_equal(agg, five[:, 1:5]) or not np.allclose(
            m[:, :, 7].sum(1), five[:, 5], rtol=1e-7, atol=1e-6):
        return 'five_minute_mismatch'
    return 'ok'


def totals(paths):
    filled = [p for p in paths if p['state'] == 'filled']
    net = [p['net'] for p in filled]
    loss = -sum(min(x, 0) for x in net)
    return dict(n=len(paths), statuses=dict(Counter(p['state'] for p in paths)), fills=len(filled),
                wins=sum(v > 0 for v in net), avg_gross=avg([p['gross'] for p in filled]),
                avg_net=avg(net), pf=sum(max(x, 0) for x in net)/loss if loss else None,
                right=sum(p['correct'] for p in filled),
                reasons=dict(Counter(p['reason'] for p in filled)))


def collect(tag, table, tape, minutes):
    first = int(tape[0, 0])
    data = []
    for row in table:
        t = int(row['t'])
        i = (t-first)//STEP
        require(t == tape[i, 0] and i >= 12, 'misaligned path')
        info = control(row, tape[i-12:i, 1:5])
        five = tape[i:i+12]
        p = path(five[:, 1:5], *info)
        require(p['state'] == row['status'], 'event classification')
        if p['state'] == 'filled':
            require(p['reason'] == row['reason'] and p['end'] == int(float(row['exit_minutes'])) and
                    abs(p['net']-float(row['net'])) < 1e-6 and
                    p['correct'] == (row['hit30'] == 'True'), 'independent path result differs')
        event = dict(t=t, side=info[0], limit_bp=info[3], raw=p,
                     protected=path(five[:, 1:5], *info, protection=True))
        if tag == 'year':
            index = i-184*288
            m = minutes[index:index+12] if index >= 0 else None
            event['check'] = 'before_archive' if m is None else checked_minute(m, five)
            if event['check'] == 'ok':
                trail = m.reshape(60, 12)[:, 3:7]
                event.update(minute=path(trail, *info), veto=path(trail, *info, protection=True),
                             later=path(trail, *info, delay=6, protection=True))
        data.append(event)
    return data


def compare(data):
    allowed = [x for x in data if x['check'] == 'ok']
    both = [(x['veto'], x['later']) for x in allowed
            if x['veto']['state'] == x['later']['state'] == 'filled']
    diff = [b['net']-a['net'] for a, b in both]
    return dict(integrity=dict(Counter(y['check'] for y in data)),
                aggregates={k: totals([y[k] for y in allowed])
                            for k in ('raw', 'minute', 'protected', 'veto', 'later')},
                same_clock_exit_changes=sum(r['raw'].get('reason') != r['minute'].get('reason')
                                            for r in allowed),
                paired=dict(fills=len(both), improved=sum(v > 1e-7 for v in diff),
                            worsened=sum(v < -1e-7 for v in diff), mean_delta=avg(diff)))


def add_funding(rows, tape):
    text = read(BASE/'codex-b/data/okx-funding.csv', 'funding').decode()
    rates = {int(a['ts_ms']): float(a['rate']) for a in csv.DictReader(io.StringIO(text))}
    dates = [int(t) for t in tape[-90*288:, 0] if not t % (8*3600000)]
    first = int(tape[0, 0])
    complete = (len(dates) == 270 and set(dates) <= set(rates))
    if not complete:
        return {'incomplete': True}
    adjustments = []
    for r in rows:
        p = r['raw']
        if p['state'] != 'filled':
            continue
        lo, hi = (r['t']+p[k]*M for k in ('start', 'end'))
        minimum = maximum = 0.
        for date in dates:
            if lo <= date <= hi:
                mark = tape[(date-first)//STEP-1, 8]
                require(math.isfinite(mark) and mark > 0., 'invalid mark')
                delta = -r['side']*rates[date]*float(mark)/p['entry']*10000.
                if date == lo or date == hi:
                    minimum, maximum = min(0., delta), max(0., delta)
                else:
                    minimum = maximum = delta
                r['funding'] = dict(t=date, mark=float(mark), rate=rates[date],
                                    edge=date in (lo, hi), change=delta)
        adjustments.append([p['net'], p['net']+minimum, p['net']+maximum])
    x = np.array(adjustments)
    return dict(events=len(dates), holds=len(x),
                interior=sum('funding' in r and not r['funding']['edge'] for r in rows),
                boundary=sum('funding' in r and r['funding']['edge'] for r in rows),
                means=x.mean(axis=0).tolist(), profits=(x > 0).sum(axis=0).tolist())


def main(dest):
    annual = np.frombuffer(read(BASE/'okx.bin', 'annual'), '<f8').reshape(-1, 9)
    require(len(annual) == 365*288 and np.all(np.diff(annual[:, 0]) == STEP), 'archive gap')
    recent = np.loadtxt(io.BytesIO(gzip.decompress(read(
        HERE.parent/'joint-target/inputs/okx.csv.gz', 'extension'))), delimiter=',', skiprows=1)
    recent[:, 0] -= STEP
    with np.load(io.BytesIO(read(BASE/'okx-minute.npz', 'minute')), allow_pickle=False) as f:
        minutes = f['a']
    require(minutes.shape == (181*288, 5, 12), 'minute archive length')
    study, paths = {}, {}
    for tag in ('year', 'hold90', 'recent'):
        table = read_cases(tag)
        price = recent if tag == 'recent' else annual
        rows = collect(tag, table, price, minutes)
        block = {k: totals([r[k] for r in rows]) for k in ('raw', 'protected')}
        if tag == 'year':
            block['direction'] = check_direction(price, table)
            block['trades'] = compare(rows)
        elif tag == 'hold90':
            block['funding'] = add_funding(rows, price)
        study[tag] = block
        paths[tag] = rows
        print(tag, block['raw']['fills'], block['protected']['fills'])
    dest.mkdir(exist_ok=False, parents=True)
    for name, data in [('metrics', study), ('paths', paths)]:
        (dest/(name+'.json')).write_text(json.dumps(data, ensure_ascii=False, sort_keys=True,
                                        allow_nan=False, separators=(',', ':'))+'\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('dest', type=Path)
    main(parser.parse_args().dest)
