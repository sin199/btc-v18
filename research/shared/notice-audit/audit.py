"""Independently check archived alerts against the bar tape. No model fitting."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import struct

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
START, N, STEP = 275*288, 365*288, 300000
HASH = {n: h for h, n in (line.split('  ', 1) for line in (ROOT/'CHECKSUMS').read_text().splitlines())}


def checked(name):
    path = ROOT/name
    if sha256(path.read_bytes()).hexdigest() != HASH[name]:
        raise ValueError(name)
    return path


def source(name):
    with checked('ref/'+name+'.csv').open() as f:
        return list(csv.DictReader(f))


def windows(bars):
    c = [b[4] for b in bars]
    shocks = [0]*12
    for i in range(12, N):
        d = c[i]-c[i-12]
        sign = (1 if d > 0 else -1) if abs(d) >= (.01-1e-12)*c[i-12] else 0
        shocks.append(sign)
        if i < START+12 or not sign or sign in shocks[i-12:i]:
            continue
        start = c[i-12]
        first = next(j for j in range(i-11, i+1) if sign*(c[j]-start) >= (.0025-1e-12)*start)
        eligible = []
        for j in range(i-12, min(first, i-1, N-12)):
            entry = bars[j+2][1]
            if (sign*(c[i]-c[j]) >= (.0075-1e-12)*c[j]
                    and sign*(c[i]-entry) >= (.005-1e-12)*entry):
                eligible.append(j)
        yield i, sign, first, eligible


def audit(bars, events, calls, refs, key):
    stamp = lambda i: int(bars[i][0])+STEP
    sent, net, right = {}, [], 0
    for r in calls:
        j, s = int(r['i']), int(r['s'])
        assert START <= j < N-12 and stamp(j) == int(r['t']) and j not in sent and abs(s) == 1
        sent[j] = s
        entry, finish = bars[j+2][1], bars[j+12][4]
        correct = s*(finish-bars[j][4]) > 0
        assert correct == (r['right'] == 'True')
        right += correct
        a, b = entry*(1+s*.0002), finish*(1-s*.0002)
        net.append((s*(b-a)-.0005*(a+b))/entry*10000)
    assert list(sent) == sorted(sent) and all(b-a > 6 for a,b in zip(sent, list(sent)[1:]))
    rows, used = [], set()
    for (end, s, first, window), ref in zip(events, refs, strict=True):
        assert (end,s,first) == tuple(int(ref[n]) for n in ['e','d','first'])
        matched = next((i for i in window if sent.get(i) == s and i not in used), None)
        if matched is not None:
            assert int(float(ref['hitT'])) == stamp(matched)
            used.add(matched)
        else:
            assert not ref['hitT']
        feasible = [i for i in window if first-i >= 2]
        if 'early' in ref:
            assert len(feasible) == int(ref['possible'])
            assert (matched is not None and first-matched >= 2) == (ref['early'] == 'True')
        offered = [i for i in feasible if i in sent]
        if matched is not None and first-matched >= 2:
            reason = 'early'
        elif not feasible:
            reason = 'no_window'
        elif not offered:
            reason = 'no_alert'
        elif all(sent[i] != s for i in offered):
            reason = 'opposite'
        else:
            reason = 'already_used'
        rows.append(dict(**key, e=end, side=s, first=first, hit=matched,
                         minutes_to_first=(first-matched)*5 if matched is not None else None,
                         possible=len(feasible), offered=len(offered), reason=reason))
    counts = {v:sum(r['reason'] == v for r in rows)
              for v in ['early','no_window','no_alert','opposite','already_used']}
    bound = sum(r['offered'] > 0 for r in rows)
    assert sum(counts.values()) == len(rows)
    result = dict(**key, alerts=len(sent), events=len(rows), hits=len(used), **counts,
                  timing_bound=bound, early_recall=counts['early']/len(rows),
                  unmatched_rate=1-len(used)/len(sent), right=right,
                  accuracy=right/len(sent), net_bp=sum(net)/len(net))
    return result, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    output = parser.parse_args().output
    output.mkdir(exist_ok=True, parents=True)
    calls, refs = source('alerts'), source('events')
    # Independent replication of the subsequently published timing run.
    replay = HERE.parent/'a02-timing/results'
    def load(name):
        with (replay/(name+'.csv')).open() as f:
            return [dict(row, k=row['market']) for row in csv.DictReader(f)]
    new_calls, new_refs, aggregate = map(load, ['alerts','events','summary'])
    totals, detail = [], []
    for k, name, width in [('bn','binance.bin',10), ('okx','okx.bin',9)]:
        bars = list(struct.iter_unpack(f'<{width}d', checked(name).read_bytes()))
        assert len(bars) == N and all(b[0] == 1765843200000+i*STEP for i,b in enumerate(bars))
        events = list(windows(bars))
        for m in ['Price','R15','Neutral','A02','Vol']:
            def select(records):
                return [r for r in records if r['k'] == k and r['method'] == m]
            key = dict(venue=k, method=m)
            total, rows = audit(bars, events, select(new_calls), select(new_refs), key)
            if m in ('Price','R15','Neutral'):
                assert (total, rows) == audit(bars, events, select(calls), select(refs), key)
            r, = [x for x in select(aggregate) if x['side'] == '0']
            for name in ('hits','alerts','events','early'):
                assert int(r[name]) == total[name]
            assert abs(float(r['mean_net_bp']) - total['net_bp']) < 1e-9
            totals.append(total)
            detail.extend(rows)
    for name, records in [('summary',totals), ('events',detail)]:
        with (output/(name+'.csv')).open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(records[0]), lineterminator='\n')
            writer.writeheader()
            writer.writerows(records)
    print('PASS:', len(totals), 'baselines,', len(detail), 'event rows')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    main()
