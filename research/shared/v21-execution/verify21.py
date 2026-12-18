"""Audit the V21 ledger using signed price coordinates and a separate minute loop."""
import argparse
from collections import defaultdict
from math import ceil, isclose, isnan
from pathlib import Path

from market21 import BAR_MS, D, HERE, LEGACY, MINUTE, T, W10, market, np, pd, read, signals
from rules21 import first_touch, simulate

KEY = ['venue', 'source', 'period', 'entry_rule', 'exit_rule']


def close(a, b):
    assert isclose(a, b, abs_tol=1e-7, rel_tol=1e-9) or (isnan(a) and isnan(b)), (a, b)


def cost(x, y, s):
    ratio = y/x * (1-s*0.0002)
    opening = 1+s*0.0002
    return 10000*s*(ratio-opening)-5*(ratio+opening)


def settlements(venue, b):
    data = read(LEGACY.parent/'data'/f'{venue}-funding.csv')
    last = read(LEGACY/'last-funding.csv')
    result = {}
    for row in pd.concat([data, last[last.venue == venue]]).itertuples():
        slot = round((row.ts_ms-T)/BAR_MS)
        assert slot % 96 == 0 and abs(T+BAR_MS*slot-row.ts_ms) <= 1000
        if slot > 0:
            assert slot not in result
            result[slot] = row.rate * (b[slot-1, -1] if isnan(row.mark) else row.mark)
    return result


def clock_check(rows, venue):
    versions = read(LEGACY/'results/decisions.csv.gz')
    clean = read(W10/'decisions.csv.gz')
    for source, subset in rows.groupby('source'):
        all_rows = clean if source=='Clean' else versions
        active = all_rows[(all_rows.venue==venue) & (all_rows[source].fillna(0)!=0)]
        assert dict(zip(active.i, active[source])) == dict(zip(subset.i, subset.side))


def check_entry(r, bars):
    i, s = r.i, r.side
    assert r.signal_ms==T+(i+1)*BAR_MS and bars[i][3]==round(10*r.close)
    ranges = [max(h-l, abs(h-bars[j-1][3]), abs(l-bars[j-1][3]))
              for j in range(i-13, i+1) for _, h, l, _ in [bars[j]]]
    unit = max(ceil(sum(ranges)*3/28), ceil(3*bars[i][3]/1000))
    assert unit==round(10*r.distance)
    when = i
    if r.entry_rule!='Direct':
        sign = s if r.entry_rule=='Breakout' else -s
        assert round(10*r.trigger)==bars[i][3]+sign*ceil(unit/2)
        when = next((j for j in range(i+1, i+4) if
                     sign*2*(bars[j][3]-bars[i][3]) >= unit), None)
    if when is None:
        assert r.reason=='skip' and not r.filled and r.per_signal_bp==0
        assert all(isnan(x) for x in (r.entry, r.exit_price, r.decision, r.net_bp, r.exit_ms))
    else:
        assert r.filled and r.decision==when and r.start==when+2
        assert r.entry_ms==T+(when+2)*BAR_MS and round(r.entry*10)==bars[when+2][0]
    return unit


def walk(r, unit, bars, minutes):
    s, start, end, rule = r.side, int(r.start), r.i+12, r.exit_rule
    x = s*bars[start][0]
    floor = s*round(r.be*10)
    assert cost(x, floor, s)>=-1e-8 and cost(x, floor-1, s)<0
    stop = x-unit
    cap = float('inf')
    if rule=='Fixed':
        stop, cap = x-ceil(abs(x)/400), x+ceil(abs(x)/200)
    if rule in ('Box', 'Lock', 'Trail'):
        cap = x+2*unit
    if rule=='Hold':
        stop = -float('inf')
    close(r.initial, s*stop/10 if np.isfinite(stop) else np.nan)
    close(r.target, s*cap/10 if np.isfinite(cap) else np.nan)
    peak = x
    reason = 'initial'
    changes = []
    for j in range(start, end+1):
        # All frozen windows have full one-minute coverage. Inspect even uneventful bars.
        for minute, (o, h, l, _) in enumerate(minutes[j]):
            low, high = sorted((s*l, s*h))
            peak = max(peak, high)
            if low <= stop or high >= cap:
                opened = s*o
                at_open = not stop < opened < cap
                target = opened >= cap or low > stop
                price = cap if target else min(stop, opened)
                assert r.double == (not at_open and low <= stop and high >= cap)
                assert r.gap == (opened < stop or opened > cap)
                assert (r.exit_i, r.offset, r.width)==(j, minute, int(not at_open))
                assert r.reason==('target' if target else reason)
                assert round(10*r.stop)==s*stop and round(10*r.exit_price)==s*price
                return changes
        if j==end or rule not in ('Lock','Trail','Runner') or peak < x+unit:
            continue
        tight = rule=='Runner' and peak >= x+2*unit
        new = floor if rule=='Lock' else max(floor, peak-(ceil(unit/2) if tight else unit))
        if new > stop:
            stop = new
            reason = 'profit' if tight else ('breakeven' if stop==floor else 'trail')
            changes.append((j+1, s*peak/10, s*stop/10, reason))
    assert r.reason=='expiry' and r.exit_i==end and r.offset==5 and r.width==0
    close(r.stop, s*stop/10 if np.isfinite(stop) else np.nan)
    assert round(10*r.exit_price)==bars[end][3]
    return changes


def account(r, due):
    assert r.exit_ms==T+BAR_MS*r.exit_i+r.offset*MINUTE
    assert r.exit_end_ms==r.exit_ms+(MINUTE-1 if r.width else 0)
    payment = 0
    slot = (int(r.start)//96+1)*96
    if T+slot*BAR_MS <= r.exit_end_ms:
        payment = -10000*r.side*due.get(slot, np.nan)/r.entry
    close(r.funding_bp, payment)
    value = cost(r.entry, r.exit_price, r.side)
    close(value, r.per_signal_bp)
    close(value, r.net_bp)
    close(value+payment, r.funded_bp)


def edge_cases():
    for side in (1,-1):
        stop, cap = 1000-20*side, 1000+40*side
        inside = [[1000, 1060, 940, 1000]]
        assert first_touch(inside, side, stop, cap, False).price==stop
        assert first_touch(inside, side, stop, cap, True).price==cap
        # A gap through a stop takes precedence even if the same bar hits the target.
        inside[0][0] = stop-10*side
        assert first_touch(inside, side, stop, cap, True).price==stop-10*side
        inside[0][0] = cap+side
        assert first_touch(inside, side, stop, cap, False).price==cap
        bars = [[1000, 1000, 1000, 1000] for _ in range(13)]
        bars[2] = [1000, max(1000, cap), min(1000, cap), 1000]
        trade, moves = simulate(bars, {}, 0, 2, side, 20, 'Runner')
        assert moves==[(3, cap, 1000+30*side, 'profit')]
        assert trade['exit_i']==3 and trade['gap'] and trade['exit_price']==1000


def check_pairs(book, folder):
    rng = np.random.default_rng(210001)
    counts = np.zeros((10000, 90), dtype=int)
    for k in range(10000):
        dates = np.concatenate([np.arange(j, j+7) for j in rng.integers(0,90,13)])[:90]
        counts[k] = np.bincount(dates % 90, minlength=90)
    tests = read(folder/'tests.csv').dropna(subset=['valid'])
    assert len(tests)==4
    for row in tests.itertuples():
        sub = book[(book.source=='Clean') & (book.venue==row.venue) & (book.period=='main')]
        values = sub.pivot(index='i', columns=['entry_rule','exit_rule'], values='per_signal_bp')
        base = values['Direct','Runner']
        delta = (base-values['Direct','Hold'] if row.test=='exit' else values['Breakout','Runner']-base)
        weights = counts[:, delta.index//D-275]
        samples = (weights @ delta.to_numpy()) / weights.sum(1)
        close(row.delta, delta.mean())
        np.testing.assert_allclose([row.lo, row.hi], np.quantile(samples,[.00625,.99375]), atol=1e-7)


def audit(folder, output):
    if output.exists() or not __debug__:
        raise ValueError('Use a new audit directory and enable assertions')
    edge_cases()
    book = read(folder/'trades.csv.gz')
    updates = defaultdict(list)
    for r in read(folder/'moves.csv.gz').itertuples():
        updates[r.venue,r.source,r.i,r.entry_rule,r.exit_rule].append((r.active_i,r.extreme,r.stop,r.reason))
    checks, effects = [], []
    for venue, calls in signals().groupby('venue'):
        clock_check(calls, venue)
        b, ticks, minutes, coverage = market(venue, calls)
        assert coverage.minute_ok.all()
        bars, due = ticks.tolist(), settlements(venue, b)
        data = book[book.venue==venue]
        assert len(data)==21*len(calls) and not data.duplicated(KEY+['i']).any()
        for key, group in data.groupby(KEY):
            current = calls[(calls.source==key[1]) & (calls.period==key[2])]
            np.testing.assert_array_equal(group[['i','side']], current[['i','side']])
            free = 0
            moves = 0
            for r in group.itertuples():
                assert r.accepted_serial==(r.signal_ms>=free)
                if r.accepted_serial:
                    free = r.exit_end_ms if r.filled else r.signal_ms+15*MINUTE
                unit = check_entry(r, bars)
                if r.filled:
                    actual = walk(r, unit, bars, minutes)
                    assert actual==updates.pop((venue,r.source,r.i,r.entry_rule,r.exit_rule), [])
                    moves += len(actual)
                    account(r, due)
                    close(r.expiry_bp, cost(r.entry, bars[r.i+12][3]/10, r.side))
            tag = dict(zip(KEY, key))
            checks.append(dict(**tag, rows=len(group), fills=group.filled.sum(), moves=moves,
                               serial=group.accepted_serial.sum()))
            filled = group[group.filled]
            diff = filled.net_bp-filled.expiry_bp
            effects.append(dict(**tag, helped=(diff>0).sum(), hurt=(diff<0).sum(),
                protected_bp=diff.clip(lower=0).sum()/len(group), lost_bp=-diff.clip(upper=0).sum()/len(group),
                saved_losses=((filled.net_bp>0)&(filled.expiry_bp<=0)).sum(),
                lost_wins=((filled.net_bp<=0)&(filled.expiry_bp>0)).sum()))
    assert not updates
    check_pairs(book, folder)
    output.mkdir(parents=True)
    pd.DataFrame(checks).to_csv(output/'checks.csv', index=False)
    pd.DataFrame(effects).to_csv(output/'exit_effect.csv', index=False, float_format='%.12g')
    print('Audited', len(book), 'decisions and four paired intervals')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, default=HERE/'results')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    audit(args.results, args.output)
