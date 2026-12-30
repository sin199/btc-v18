"""D6/G1 offline diagnostics from the two fixed local sources in PLAN.md."""
import json
import os
from pathlib import Path
import subprocess
import sys

for key in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
    os.environ[key] = '1'

import numpy as np
import pandas as pd

import train_d6 as d6
from core import CAL, D, END, H, STEP, SYMBOL, archive, digest, features, probability, validate
from train import fit_head

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'forward'))
import model as d1

EXTENSION = HERE.parent / 'joint-target' / 'inputs'
INPUT_HASH = {
    'bn': 'e94e43207971d9e8ab25c8970eba767ff9ce38a06e8fe01f3a5e70aaf39402a4',
    'okx': '9657e1db1cc6db2b163f532b467e8d4f65afe5b553689603d2681673dc358f2f'
}
GUARD = """
import {readFileSync} from 'node:fs';
import {contextFor, guardFor} from './guard.mjs';
const {bars, venue, base, scores, cuts} = JSON.parse(readFileSync(0, 'utf8'));
const calls = base.map((directions, j) => {
  const context = contextFor(bars.slice(j, j+13));
  const {t, close} = context;
  const d6 = {version:'V23-D6', t, venue, scores:scores[j], cuts};
  const quote = {venue, t, price:close};
  return guardFor({context, venue, t, directions, d6}, quote).shown;
});
process.stdout.write(JSON.stringify(calls));
"""


def fit_prefix(venue):
    # Train separately before loading the full tape. No holdout labels for any head.
    b = archive(venue, CAL)
    f = features(b)
    heads = []
    for h in d1.HORIZONS:
        idx, y = d1.targets(b.close.to_numpy(), h)
        assert idx[-1] + h//5 < CAL
        x = f.to_numpy()[idx]
        heads.append([fit_head(kind, x, y, x[::37]) for kind in d1.FAMILIES])
    return dict(heads=heads, features=list(f)), d6.fit(b, venue)


def extension(venue):
    path = EXTENSION / f'{venue}.csv.gz'
    if digest(path) != INPUT_HASH[venue]:
        raise ValueError('extension changed')
    b = pd.read_csv(path, float_precision='round_trip')
    validate(b)
    # December 17 UTC as warm-up, through December 28 UTC inclusive.
    first = int(pd.Timestamp('2026-12-17', tz='UTC').timestamp()*1000)
    np.testing.assert_array_equal(b.t, first + np.arange(1, 12*D + 1)*STEP)
    return b


def votes(b, start, venue, old, new):
    # Exclude the last hour even from feature construction for decision rows.
    tape = b.iloc[start-D:len(b)-H].reset_index(drop=True)
    f = features(tape)
    if list(f) != old['features'] or d1.HORIZONS != tuple(new['horizons']):
        raise ValueError('forecast schema differs')
    x = f.to_numpy()[D:]
    base = np.column_stack([
        np.where(probability(a, x)[:, 1] + probability(c, x)[:, 1] > 1., 1, -1)
        for a, c in old['heads']
    ])
    scores = d6.predict(tape, new)[D:]
    payload = dict(bars=tape.iloc[D-12:].to_dict('records'), venue=venue,
                   base=base.tolist(), scores=scores.tolist(), cuts=new['cuts'])
    output = subprocess.check_output(
        ['node', '--input-type=module', '-e', GUARD], cwd=HERE.parent/'supervised'/'live',
        input=json.dumps(payload, allow_nan=False), text=True)
    shown = np.asarray(json.loads(output))
    candidate = np.sign(scores).astype(int)
    assert shown.shape == candidate.shape == base.shape == (len(b)-H-start, 3)
    assert np.all((shown == 0) | ((shown == base) & (shown == candidate)))
    return base, candidate, shown


def longest_down(side):
    # Every abstention or long ends a run at the specified sampling interval.
    breaks = np.flatnonzero(np.r_[True, side != -1, True])
    return int(np.diff(breaks).max() - 1)


def count(y, prior, base, candidate, shown):
    on = shown != 0
    g = int(on.sum())
    row = dict(n=len(y), actual_up=(y > 0).sum(), actual_down=(y < 0).sum(),
               flat=(y == 0).sum(), trend=(prior*y > 0).sum(), fade=(prior*y < 0).sum())
    for name, side in [('d1', base), ('d6', candidate), ('g1', shown)]:
        correct = side*y > 0
        metrics = dict(calls=(side != 0).sum(), down=(side < 0).sum(),
                       down_run=longest_down(side), hits=correct.sum(),
                       up_hits=(correct & (y > 0)).sum(),
                       down_hits=(correct & (y < 0)).sum())
        row.update({name+'_'+k: int(v) for k, v in metrics.items()})
    row.update(g1_up_base=(on & (y > 0)).sum(), g1_down_base=(on & (y < 0)).sum(),
               g1_flat=(on & (y == 0)).sum(), g1_trend=(on & (prior*y > 0)).sum(),
               g1_fade=(on & (prior*y < 0)).sum(), abstain=len(y)-g,
               blocked_wrong=((~on) & (base*y <= 0)).sum(),
               blocked_right=((~on) & (base*y > 0)).sum())
    assert row['g1_hits'] + row['blocked_right'] == row['d1_hits']
    assert row['blocked_right'] + row['blocked_wrong'] == len(y)-g
    assert row['g1_up_base'] + row['g1_down_base'] + row['g1_flat'] == g
    return row


def compare(venue, period, b, start, old, new):
    predictions = votes(b, start, venue, old, new)
    close = b.close.to_numpy()
    for j, h in enumerate(d1.HORIZONS):
        for stride in (1, h//5):
            idx = np.arange(start, len(b)-H, stride)
            y = np.sign(close[idx+h//5] - close[idx])
            prior = np.sign(close[idx] - close[idx-12])
            sides = [p[::stride, j] for p in predictions]
            stats = count(y, prior, *sides)
            yield dict(period=period, venue=venue, minutes=h, stride=stride,
                       first_t=int(b.t.iloc[idx[0]]), last_t=int(b.t.iloc[idx[-1]]), **stats)


def run():
    for venue in SYMBOL:
        old, new = fit_prefix(venue)
        yield from compare(venue, '90d', archive(venue, END), CAL, old, new)
        yield from compare(venue, 'dec18-28', extension(venue), D, d1.load(venue), d6.load(venue))


if __name__ == '__main__':
    result = pd.DataFrame(run())
    result.to_csv(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE/'holdout.csv', index=False)
    print(result[['period','venue','minutes','stride','n','d1_hits','d6_hits','g1_calls',
                  'g1_hits','g1_up_base','g1_down_base','g1_trend','g1_fade']].to_string(index=False))
