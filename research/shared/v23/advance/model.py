"""V23 A1. All training, calibration and prediction operations are label-separated."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
import argparse
from pathlib import Path
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
for folder in ('foundation', 'supervised'):
    sys.path.insert(0, str(ROOT.parent / folder))

import numpy as np
import pandas as pd
from core import (D, H, STEP, HISTORY, TRAIN, CAL, END, SIDES, COLS, SYMBOL, archive,
                  validate, features, probability, scores, select, save, digest)
from train import fit_head
from predict import load
from labels import outcomes
from audit import first_touch

YEARS = (2025, 2026)
EARLIER = ROOT.parents[1] / 'w11-expansion/inputs/earlier.csv.gz'


def guard():
    if not __debug__:
        raise RuntimeError('Assertions required')
    subprocess.run(['sha256sum', '--quiet', '-c', 'INPUTS.sha256'], cwd=ROOT, check=True)


def market(year, venue, n):
    if year == 2026:
        return archive(venue, n)
    assert year == 2025 and venue in SYMBOL
    start = pd.Timestamp('2024-12-16', tz='UTC').value // 10**6
    old = pd.read_csv(EARLIER, skiprows=range(1, END+1) if venue == 'okx' else None,
                      nrows=n, float_precision='round_trip')
    assert len(old) == n and old.venue.eq(venue).all()
    b = old[list('tohlcv')].copy()
    b.columns = COLS
    np.testing.assert_array_equal(b.t, start + np.arange(n) * STEP)
    b['t'] += STEP
    assert b.volume.ge(0).all() and np.isfinite(b.values).all()
    return b


def spans(b):
    # Never bridge a zero-volume interruption. A whole warmup is required again.
    edges = np.diff(np.r_[False, b.volume.to_numpy() > 0, False].astype(int))
    return zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))


def inputs(b):
    blocks = []
    for lo, hi in spans(b):
        if hi-lo > HISTORY:
            part = features(b.iloc[lo:hi].reset_index(drop=True)).iloc[HISTORY:]
            part.index += lo
            blocks.append(part)
    x = pd.concat(blocks).reindex(b.index)
    return x


def clocks(b, x):
    local = pd.to_datetime(b.t, unit='ms', utc=True).dt.tz_convert('America/New_York')
    minute = local.dt.hour * 60 + local.dt.minute
    work = local.dt.weekday < 5
    angle = 2*np.pi*minute/1440
    a = x.assign(ny_sin=np.sin(angle), ny_cos=np.cos(angle), weekday=work.astype(int))
    for at in (510, 570):
        # Each anchor strictly follows T, capped before the next local day matters.
        a[f'ny_until_{at}'] = (at-minute).where(work & (minute < at), 120).clip(upper=120)
    return a.round(6)


def fit(year, venue, out):
    b = market(year, venue, CAL)
    x = inputs(b)
    a = clocks(b, x)
    valid = x.notna().all(axis=1).to_numpy()
    volume_ok = b.volume.gt(0).rolling(H+1).min().shift(-H).eq(1).to_numpy()
    ix = np.arange(CAL)
    train = np.flatnonzero(valid & volume_ok & (ix < TRAIN-H))
    cal = np.flatnonzero(valid & (ix >= TRAIN) & (ix < CAL-H))
    assert train[-1] + H < cal[0] and cal[-1] + H < CAL
    y = outcomes(b.iloc[:TRAIN])
    step, side = first_touch(b.iloc[:TRAIN])
    aim = np.where((step >= 4) & (side == y['direction']), side, 0)
    heads = {str(s): fit_head('boost', a.values[train], (aim[train] == s).astype(int),
                              a.values[cal]) for s in SIDES}
    active = dict(features=list(a), heads=heads, name='A1')
    active['cuts'] = np.quantile(rate(active, a.iloc[cal]), .98, axis=0).tolist()
    if year == 2026:
        base = load(venue)
        old = dict(features=base['features'], heads=base['heads'], cuts=base['cuts'], name='V23')
    else:
        direction = y['direction'][train]
        oldheads = {'direction': fit_head('boost', x.values[train], direction, x.values[cal])}
        for s in SIDES:
            tr = train[direction == s]
            oldheads[str(s)] = fit_head('boost', x.values[tr], y[s]['win'][tr].astype(int), x.values[cal])
        old = dict(features=list(x), heads=oldheads, name='V23')
        old['cuts'] = np.quantile(rate(old, x.iloc[cal]), .98, axis=0).tolist()
    record = dict(year=year, venue=venue, train_n=len(train), cal_n=len(cal),
                  train_label_until=int(b.t.iat[train[-1]+H]), cal_last=int(b.t.iat[cal[-1]]),
                  test_start=int(b.t.iat[-1]+STEP), V23=old, A1=active)
    save(out/f'{venue}{year}.json', record)
    print(year, venue, len(train), len(cal), active['cuts'], flush=True)


def rate(m, frame):
    assert m['features'] == list(frame)
    raw = frame.to_numpy()
    assert np.isfinite(raw).all()
    if m['name'] == 'V23':
        return scores(m, raw)[0]
    return np.column_stack([probability(m['heads'][str(s)], raw)[:, 1] for s in SIDES])


def forecast(record, b):
    # The test segments have no missing bars in the required feature windows.
    validate(b.iloc[CAL-HISTORY:].reset_index(drop=True))
    base = inputs(b)
    x = base.iloc[CAL:END-H]
    a = clocks(b, base).loc[x.index]
    result = pd.DataFrame(dict(i=x.index, t=b.t.loc[x.index], year=record['year'], venue=record['venue']))
    assert result.t.iat[0] == record['test_start']
    for name, data in [('V23', x), ('A1', a)]:
        m = record[name]
        raw = rate(m, data)
        strength = raw / m['cuts']
        result[name+'_up'], result[name+'_down'] = raw.T
        result[name] = np.sign(strength[:, 0]-strength[:, 1]).astype(int)
        result[name+'_sent'] = select(raw, m['cuts'], result.t.to_numpy())[0]
    result['hour'] = np.sign(b.close.diff(12).loc[x.index]).astype(int)
    result['long'], result['short'] = 1, -1
    return result[result.V23_sent.ne(0) | result.A1_sent.ne(0)].reset_index(drop=True)


def run(command, out, locked):
    guard()
    out.mkdir(parents=True, exist_ok=False)
    if command == 'fit':
        for y in YEARS:
            for k in SYMBOL:
                fit(y, k, out)
        save(out/'lock.json', {p.name: digest(p) for p in sorted(out.glob('*.json'))})
        return
    records = json.loads((locked/'lock.json').read_text())
    rows = []
    for y in YEARS:
        for k in SYMBOL:
            path = locked/f'{k}{y}.json'
            assert digest(path) == records[path.name]
            r = json.loads(path.read_text())
            assert (r['year'], r['venue']) == (y, k)
            rows.append(forecast(r, market(y, k, END)))
    calls = pd.concat(rows, ignore_index=True)
    expected = pd.read_csv(ROOT.parent/'supervised/results/calls.csv').query('method == "V23"')
    got = calls.query('year == 2026 and V23_sent != 0')
    np.testing.assert_array_equal(got[['venue','i','t','V23_sent']], expected[['venue','i','t','side']])
    calls.to_csv(out/'calls.csv', index=False)
    print(calls.groupby(['year','venue'])[['V23_sent','A1_sent']].agg(lambda a: a.ne(0).sum()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['fit','forecast'])
    parser.add_argument('out', type=Path)
    parser.add_argument('--locked', type=Path, default=ROOT/'locked')
    args = parser.parse_args()
    run(args.command, args.out, args.locked)
