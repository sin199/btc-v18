"""EL01 independent, streaming verification. Needs only 5-minute inputs and the frozen grid."""
import argparse
import bisect
import calendar
import csv
import gzip
import json
import math
from collections import deque
from datetime import date
from pathlib import Path

import numpy as np


def utc(year, month, day=1):
    return calendar.timegm((year, month, day, 0, 0, 0)) * 1000


STEP = 300_000
WINDOW = 672
START = utc(2021, 12)
GAP = utc(2023, 12)
TEST = utc(2023, 12, 2)
LAST = utc(2026, 12) - 75 * 60_000
SCALE = 100_000_000
FIELDS = ('t', 'ready', 'quiet', 'side', 'candidate', 'eligible', 'alert', 'raw_alert')


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def month(data, key, year, mon, gaps):
    filename = f'{key}-{year:04}-{mon:02}.npz'
    with np.load(data / filename, allow_pickle=False) as archive:
        x = archive['bars']
    require(x.ndim == 2 and x.shape[1] == 7 and np.isfinite(x).all(), filename)
    n = 288 * calendar.monthrange(year, mon)[1]
    t0 = utc(year, mon)
    positions = (x[:, 0].astype(np.int64) - t0) // STEP
    require(np.all((0 <= positions) & (positions < n)) and
            np.all(np.diff(positions) > 0) and np.all(x[:, 0] == t0 + STEP * positions),
            f'Invalid or duplicate clock in {filename}')
    values = np.rint(x[:, 1:] * SCALE).astype(np.int64)
    require(np.all(np.abs(values / SCALE - x[:, 1:]) < 1e-9), f'Precision in {filename}')
    o, h, low, c, vol, buy = values.T
    require(np.all((0 < low) & (low <= np.minimum(o, c)) & (np.maximum(o, c) <= h) &
                   (buy >= 0) & (buy <= vol)), f'Invalid OHLC or flow in {filename}')
    # Missing slots remain absent. A triplet with any missing slot cannot form a bar.
    missing = np.setdiff1d(np.arange(n), positions, assume_unique=True)
    if len(missing):
        gaps[filename] = (t0 + missing * STEP).tolist()
    index = dict(zip(positions.tolist(), values.tolist()))
    for i in range(0, n, 3):
        a, b, c = (index.get(k) for k in range(i, i + 3))
        if a is None or b is None or c is None:
            yield None
        else:
            yield (a[0], max(a[1], b[1], c[1]), min(a[2], b[2], c[2]), c[3],
                   a[4] + b[4] + c[4], a[5] + b[5] + c[5], min(a[4], b[4], c[4]) > 0)


def volume_test(sorted_volumes, volume):
    n = len(sorted_volumes)
    return 2 * volume > sorted_volumes[(n - 1) // 2] + sorted_volumes[n // 2]


def decisions(data, gaps):
    history = deque()
    volumes = []
    for ordinal in range(2021 * 12 + 10, 2026 * 12 + 11):
        year, month0 = divmod(ordinal, 12)
        mon = month0 + 1
        series = [month(data, key, year, mon, gaps) for key in ('bt5', 'et5')]
        for number, (btc, eth) in enumerate(zip(*series, strict=True), 1):
            t = utc(year, mon) + 3 * STEP * number
            if t > LAST:
                return
            valid = bool(btc and eth and btc[6] and eth[6])
            e = (eth[3] - eth[0]) / eth[0] if eth else 0.0
            if t >= START:
                require(len(history) == WINDOW, f'Warm-up missing at {t}')
                ready = valid and len(volumes) >= 660
                quiet = bool(btc and 500 * max(btc[1] - btc[0], btc[0] - btc[2]) < btc[0])
                side = (e > 0) - (e < 0)
                strength = None
                candidate = False
                if ready:
                    # Direct summation over the preceding joint observations, never today's slot.
                    squares = math.fsum(x[1] for x in history if x is not None)
                    strength = abs(e) * math.sqrt(len(volumes) / squares) if squares > 0 else math.nan
                    same = eth[5] if side > 0 else eth[4] - eth[5]
                    candidate = (quiet and side != 0 and strength >= 1 - 1e-12
                                 and volume_test(volumes, eth[4]) and 100 * same >= 55 * eth[4])
                yield t, int(ready), int(quiet), side, int(candidate), strength
            if len(history) == WINDOW:
                old = history.popleft()
                if old is not None:
                    pos = bisect.bisect_left(volumes, old[0])
                    require(volumes.pop(pos) == old[0], 'Bad volume expiration')
            if valid:
                bisect.insort(volumes, eth[4])
                history.append((eth[4], e * e))
            else:
                history.append(None)


def as_int(value):
    if value.lower() in ('true', 'false'):
        return int(value.lower() == 'true')
    return int(value)


def check(data, locked):
    gaps = {}
    events = list(decisions(data, gaps))
    require(len(events) == (LAST - START) // (3 * STEP) + 1, 'Unexpected grid size')
    thresholds = json.loads((locked / 'thresholds.json').read_text())
    limits, training = {}, {}
    for side in (1, -1):
        vals = sorted(strength for t, _, _, s, candidate, strength in events
                      if START <= t < GAP and candidate and side == s)
        training[side] = len(vals)
        limits[side] = vals[-288] if len(vals) >= 288 else 1.0
        require(math.isclose(float(thresholds[str(side)]), limits[side], abs_tol=1e-12, rel_tol=1e-12),
                f'Threshold mismatch for {side}, expected {limits[side]}')
    next_time = {}
    checked = {}
    max_error, audited = 0.0, 0
    with gzip.open(locked / 'grid.csv.gz', 'rt', newline='') as f:
        grid = csv.DictReader(f)
        require(set(FIELDS).issubset(grid.fieldnames or []), 'Missing columns')
        for expected, found in zip(events, grid, strict=True):
            t, ready, quiet, side, candidate, strength = expected
            phase = 'calibration' if t < GAP else 'gap' if t < TEST else 'test'
            eligible = int(candidate and strength >= limits[side] - 1e-12)
            includes = []
            counts = checked.setdefault(phase, dict(rows=0, ready=0, candidate=0, eligible=0,
                                                    long=0, short=0, raw_alert=0))
            for name, signal in [('alert', eligible), ('raw_alert', candidate)]:
                key = (phase, name)
                fire = int(phase != 'gap' and signal and t >= next_time.get(key, 0))
                if fire:
                    next_time[key] = t + 3_600_000
                includes.append(fire)
            predicted = (t, ready, quiet, side, candidate, eligible, *includes)
            for col, value in zip(FIELDS, predicted, strict=True):
                require(as_int(found[col]) == value, f'{t} {col}: expected {value}, got {found[col]}')
            if ready:
                actual = float(found['strength'] or 'nan')
                if math.isnan(strength):
                    require(math.isnan(actual), f'{t} invalid zero-scale score')
                else:
                    error = abs(actual - strength)
                    require(error <= 1e-10, f'{t} strength differs by {error}')
                    max_error = max(max_error, error)
                    audited += 1
            counts['rows'] += 1
            counts['ready'] += ready
            counts['candidate'] += candidate
            counts['eligible'] += eligible
            counts['long'] += includes[0] * (side == 1)
            counts['short'] += includes[0] * (side == -1)
            counts['raw_alert'] += includes[1]
    return dict(rows=len(events), fields=list(FIELDS), thresholds=limits, calibration_candidates=training,
                ready_scores=audited, max_score_error=max_error,
                missing_5m_utc_ms=gaps, segments=checked)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('data', 'locked', 'out'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    report = check(args.data, args.locked)
    with args.out.open('x') as f:
        print(json.dumps(report, sort_keys=True, indent=2), file=f)
    print(report['segments'])
