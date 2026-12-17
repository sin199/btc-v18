"""Build close-time decisions before reading outcomes for the comparison."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from features import D, N, RESEARCH, T, BAR_MS

START = 275 * D
STOP = N - 12
HISTORY = '24c949d38e00ae6fd6a97fd3a777c15f384f30eb'
EXPECTED = {
    'v16/study/study.json': 'e6cabf84afaef3dd4797a8dd85a2328010fe3fc954381af442e27a7242fa5c07',
    'v17/study/bn-replay.csv': '639586a15bfbdaac3d61df33378b1ff1c07a7383b62c48a5a8e0f45cbc2128a3',
    'v17/study/okx-replay.csv': 'fca37db4adb0b363b6690a53e55aaf477282362eb2ea8fa2ae57a234aac5164b',
}


def check_inputs(root):
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    if head != HISTORY:
        raise ValueError(f'Expected history checkout {HISTORY}')
    subprocess.run(['git', 'diff', '--exit-code', 'HEAD', '--', 'versions', 'research'],
                   cwd=root, check=True)
    for name, digest in EXPECTED.items():
        path = root / 'versions' / name
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Run versions/verify.sh with pinned dependencies and check {name}')
    for row in (RESEARCH / 'CHECKSUMS').read_text().splitlines():
        digest, name = row.split('  ')
        if hashlib.sha256((RESEARCH / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f'Changed V18 input {name}')


def node(root, venue, scratch, mode):
    subprocess.run(['node', HERE / 'extract.cjs', root, venue, scratch, mode], check=True)


def logistic(x, y, train, test, strength, sd_floor=None):
    scale = StandardScaler().fit(x[train])
    if sd_floor is not None:
        scale.scale_ = np.maximum(sd_floor, np.sqrt(scale.var_))
    model = LogisticRegression(C=strength, max_iter=1000, tol=1e-9)
    model.fit(scale.transform(x[train]), y[train])
    if model.n_iter_[0] >= 1000:
        raise ValueError('Fit did not converge')
    return model.decision_function(scale.transform(x[test]))


def refit15(design, bars, splits):
    first = 35 * D
    matrix = np.fromfile(design, dtype='<f8').reshape(N - first, 255)
    sigma, up, down = matrix[:, :3].T
    x = matrix[:, 3:]
    assert np.isfinite(matrix).all()
    bar = np.arange(first, N)
    y = np.zeros(len(bar), dtype=bool)
    y[:-6] = bars[first + 6:, 4] > bars[first:-6, 4]
    previous = -10
    seeds = []
    for day in range(125, 365, 30):
        train = np.flatnonzero((bar >= (day - 90) * D) & (bar + 6 < (day - 30) * D))
        cal = np.flatnonzero((bar >= (day - 30) * D) & (bar + 6 < day * D))
        test = np.flatnonzero((bar >= day * D) & (bar < (day + 30) * D) & (bar + 1 < N))
        assert bar[train[-1]] + 6 < bar[cal[0]] and bar[cal[-1]] + 6 < bar[test[0]]
        z = logistic(x, y, train, np.r_[cal, test], .001)
        cut = np.quantile(abs(z[:len(cal)]), .90)
        splits.append(dict(model='R15x', day=day, train_n=len(train),
                           train_last_end=bar[train[-1]] + 6, cal_first=bar[cal[0]],
                           cal_last_end=bar[cal[-1]] + 6, test_first=bar[test[0]], cut=cut))
        for j, score in zip(test, z[len(cal):]):
            if abs(score) < cut or not (up[j] if score > 0 else down[j]):
                continue
            i = int(bar[j])
            if i - previous > 6:
                seeds.append([i, int(np.sign(score)), sigma[j]])
            previous = i
    return seeds


def refit17(root, venue, scratch, bars, splits):
    seeds = refit15(scratch / f'{venue}-design.bin', bars, splits)
    (scratch / f'{venue}-seeds.json').write_text(json.dumps(seeds))
    node(root, venue, scratch, 'confirm')
    features = pd.read_json(scratch / f'{venue}-features.json', precise_float=True)
    i = features.i.to_numpy()
    np.testing.assert_array_equal(i, [row[0] for row in seeds])
    side = np.array([row[1] for row in seeds])
    limit = features.limit.to_numpy()
    x = np.stack(features.vector)
    valid = side * (bars[i + 1, 4] - limit) > 0
    mature = i + 6 < N
    right = np.zeros(len(i), bool)
    touched = np.zeros(len(i), bool)
    j = i[mature]
    right[mature] = side[mature] * (bars[j + 6, 4] - bars[j + 1, 4]) > 0
    future = bars[j[:, None] + np.arange(2, 7), 4]
    touched[mature] = (side[mature, None] * (future - limit[mature, None]) <= 0).any(1)
    out = []
    for day in (275, 305, 335):
        train = np.flatnonzero(valid & (i + 6 < day * D))
        test = np.flatnonzero((i >= day * D) & (i < (day + 30) * D))
        assert i[train[-1]] + 6 < i[test[0]]
        direction = logistic(x, right, train, test, .003, .05)
        risk = logistic(x, touched, train, test, .003, .05)
        rate = touched[train].mean()
        splits.append(dict(model='R17x', day=day, train_n=len(train),
                           train_last_end=i[train[-1]] + 6, test_first=i[test[0]], cut=0.))
        out.append(pd.DataFrame(dict(i=i[test], side=side[test], limit=limit[test],
                                     valid=valid[test], direction=direction,
                                     danger=risk - np.log(rate / (1 - rate)),
                                     passed=valid[test] & (direction > 0))))
    return pd.concat(out, ignore_index=True)


def impulses(i, side):
    out = np.zeros(N, np.int8)
    index = np.asarray(i, dtype=int)
    assert len(index) == len(np.unique(index)) and ((index >= 0) & (index < N)).all()
    out[index] = side
    return out


def combine(primary, secondary):
    # Equal timestamps prefer the primary. An earlier secondary can suppress a later primary.
    merged = np.where(primary != 0, primary, secondary)
    last = -10
    for j in np.flatnonzero(merged):
        if j - last <= 6:
            merged[j] = 0
        else:
            last = j
    return merged


def active(rows, bars, review):
    state = np.zeros(N, np.int8)
    for r in rows.itertuples():
        for j in range(r.i + int(review), r.i + 6):
            if (bars[j, 4] - r.limit) * r.s <= 0:
                break
            state[j] = r.s
    return state


def sensitivity(venue):
    """Additional tests after the primary result: change only the gate or the cooldown."""
    scores = pd.read_csv(RESEARCH / 'ref/scores.csv', float_precision='round_trip')
    scores = scores[scores.k == venue]
    present = np.zeros(N, bool)
    output = {name: np.zeros(N, np.int8) for name in ('Cut95', 'NoCooldown', 'SideCooldown')}
    last = {-1: -10, 1: -10}
    last95 = -10
    for day, frame in scores.groupby('seg'):
        cal = frame[~frame.test]
        test = frame[frame.test]
        assert cal.i.max() + 12 < test.i.min() and test.i.min() >= D * day
        cut95 = np.quantile(np.maximum(cal.R15Up, cal.R15Dn), .95)
        for r in test.itertuples():
            present[r.i] = True
            if r.R15Up == r.R15Dn:
                continue
            s = 1 if r.R15Up > r.R15Dn else -1
            top = max(r.R15Up, r.R15Dn)
            if top >= cut95 and r.i > last95 + 6:
                output['Cut95'][r.i] = s
                last95 = r.i
            if top >= r.R15Cut:
                output['NoCooldown'][r.i] = s
                if r.i > last[s] + 6:
                    output['SideCooldown'][r.i] = s
                    last[s] = r.i
    return output, present


def decisions(venue, bars, root, scratch, splits):
    node(root, venue, scratch, 'design')
    signals = pd.DataFrame(json.loads((scratch / f'{venue}-signals.json').read_text()),
                           columns=['i', 'strong', 'live', 's', 'radar', 'sigma'])
    np.testing.assert_array_equal(signals.i, np.arange(START, N))
    replay = pd.read_csv(root / f'versions/v17/study/{venue}-replay.csv')
    recent = replay[replay.part == 'recent']
    raw = signals[(signals.s != 0) & (signals.i + 6 < N)]
    np.testing.assert_array_equal(raw[['i', 's']], recent[['i', 's']])
    np.testing.assert_array_equal(recent['at'], T + (recent.i + 2) * BAR_MS)
    np.testing.assert_array_equal(recent.reference, bars[recent.i + 1, 4])
    np.testing.assert_array_equal(recent.passDir, recent.valid & (recent.dir > 0))
    refit = refit17(root, venue, scratch, bars, splits)
    calls = pd.read_csv(RESEARCH / 'ref/alerts.csv')
    primary = {}
    for label, tag in [('V18', 'R15'), ('Neutral', 'Neutral')]:
        frame = calls[(calls.k == venue) & (calls.method == tag)]
        primary[label] = impulses(frame.i, frame.s)
    main = primary['V18']
    strong = impulses(signals.i, signals.strong)
    primary['V15'] = impulses(raw.i, raw.s)
    primary['Radar'] = impulses(signals.i, signals.radar)
    passed = recent[recent.passDir]
    primary['V17.1'] = impulses(passed.i + 1, passed.s)
    primary['R15x'] = impulses(refit.i, refit.side)
    accepted = refit[refit.passed]
    extra = impulses(accepted.i + 1, accepted.side)
    primary['R17x'] = extra
    primary['Combined'] = combine(main, np.where(extra * strong < 0, 0, extra))
    for name in ('V15', 'V17.1', 'Radar', 'R17x'):
        primary['V18+' + name] = combine(main, primary[name])
    primary['V18_4h'] = np.where(main * strong < 0, 0, main)
    context = dict(strong=strong, active15=active(recent, bars, False),
                   active17=active(passed, bars, True))
    if venue == 'bn':
        live = impulses(signals.i, signals.live)
        context['live16'] = live
        study = json.loads((root / 'versions/v16/study/study.json').read_text())
        starts = [(r['t'], r['s']) for r in study['events'] if r['t'] > T + START * BAR_MS]
        primary['V16'] = impulses([(t - T) // BAR_MS - 1 for t, s in starts],
                                  [s for t, s in starts])
        primary['V18_live16'] = np.where(main * live < 0, 0, main)
    additional, ready = sensitivity(venue)
    return {**primary, **additional}, context, replay, refit, ready
