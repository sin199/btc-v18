"""Second-pass exploratory diagnostics on the same samples as G1. No live data or ledger.

Run python -B check_g2.py /absolute/path/to/d5/stream [--comparison comparison.csv]
with optional --out PATH. Counts of blocked or changed decisions always refer to D1.
"""
import argparse
import json
from pathlib import Path
import subprocess

import evaluate as original
import local
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
LIVE = HERE.parent / 'supervised' / 'live'
D, CAL, H = original.D, original.CAL, original.H
GUARD = """
import {readFileSync} from 'node:fs';
import {contextFor, guardLocal} from './guard.mjs';
const {venue, bars, base, scores, cuts, localScores} = JSON.parse(readFileSync(0,'utf8'));
const shown = base.map((directions, i) => {
  const context = contextFor(bars.slice(i, i+13));
  const {t,close} = context;
  const d6 = {venue,t,version:'V23-D6',scores:scores[i],cuts};
  const local = {venue,t,version:'V23-L1',scores:localScores[i]};
  return guardLocal({venue,t,context,directions,d6,local},{venue,t,price:close}).shown;
});
process.stdout.write(JSON.stringify(shown));
"""


def offline(venue, b, start, old, new, light):
    # Never pass labels, target endpoints or the last hour of bars to the guard.
    d1, d6, g1 = original.votes(b, start, venue, old, new)
    tape = b.iloc[start-D:len(b)-H].reset_index(drop=True)
    scores = original.d6.predict(tape, new)[D:]
    np.testing.assert_array_equal(np.sign(scores), d6)
    l1 = local.predict(tape, light)[D:]
    payload = dict(venue=venue, bars=tape.iloc[D-12:].to_dict('records'), base=d1.tolist(),
                   scores=scores.tolist(), cuts=new['cuts'], localScores=l1.tolist())
    raw = subprocess.check_output(['node', '--input-type=module', '-e', GUARD], cwd=LIVE,
                                  input=json.dumps(payload, allow_nan=False), text=True)
    g2 = np.asarray(json.loads(raw))
    assert g2.shape == l1.shape == d1.shape
    idx = np.arange(start, len(b)-H)
    close = b.close.to_numpy()
    for j, minutes in enumerate(original.d1.HORIZONS):
        yield minutes, pd.DataFrame(dict(
            slot=idx-start+1, t=b.t.to_numpy()[idx], prior=np.sign(close[idx]-close[idx-12]),
            actual=np.sign(close[idx+minutes//5]-close[idx]), d1=d1[:, j], d6=d6[:, j],
            g1=g1[:, j], l1=np.sign(l1[:, j]), g2=g2[:, j]))


def metrics(group, reference):
    y, prior, d1, d6, g1, l1, g2 = (group[k].to_numpy() for k in
                                    ('actual', 'prior', 'd1', 'd6', 'g1', 'l1', 'g2'))
    assert np.isin(g2, (-1, 0, 1)).all() and np.isin(l1, (-1, 0, 1)).all()
    on = g2 != 0
    assert np.all(~on | ((g2 == l1) & ((l1 == d1) | (l1 == d6))))
    stats = original.count(y, prior, d1, d6, g1)
    stats.update(first_t=int(group.t.iloc[0]), last_t=int(group.t.iloc[-1]))
    for key, value in stats.items():
        if value != reference[key]:
            raise ValueError(f'G1 reproduction differs for {key}, got {value} expected {reference[key]}')
    for key in ('abstain', 'blocked_right', 'blocked_wrong'):
        stats['g1_' + key] = stats.pop(key)

    for name, side in [('l1', l1), ('g2', g2)]:
        correct = y*side > 0
        row = dict(calls=(side != 0).sum(), hits=correct.sum(), down=(side < 0).sum(),
                   down_run=original.longest_down(side), up_hits=(correct & (y > 0)).sum(),
                   down_hits=(correct & (y < 0)).sum())
        stats.update({name+'_'+k: v for k, v in row.items()})
    for name in ('d1', 'd6', 'g1', 'l1', 'g2'):
        calls = stats[name+'_calls']
        stats[name+'_down_rate'] = stats[name+'_down']/calls if calls else None

    # A wrong D1 that G2 withholds is not a corrected direction.
    right, fixed = d1*y > 0, g2*y > 0
    stats.update(
        g2_up_base=(on & (y > 0)).sum(), g2_down_base=(on & (y < 0)).sum(),
        g2_flat=(on & (y == 0)).sum(), g2_trend=(on & (prior*y > 0)).sum(),
        g2_fade=(on & (prior*y < 0)).sum(), g2_abstain=(~on).sum(),
        g2_blocked_wrong=(~on & ~right).sum(), g2_blocked_right=(~on & right).sum(),
        g2_d1_hits=(on & right).sum(), g2_d6_hits=(on & (d6*y > 0)).sum(),
        g2_l1_hits=(on & (l1*y > 0)).sum(), g2_flips=(on & (d1 != g2)).sum(),
        g2_corrected=(on & ~right & fixed).sum(), g2_broken=(on & right & ~fixed).sum())
    assert stats['g2_blocked_wrong'] + stats['g2_blocked_right'] == stats['g2_abstain']
    assert stats['g2_hits'] == stats['g2_d1_hits'] + stats['g2_corrected'] - stats['g2_broken']
    assert stats['g2_hits'] == stats['g2_l1_hits']
    assert stats['g2_flips'] == (stats['g2_corrected'] + stats['g2_broken'] +
                                 (on & (y == 0) & (d1 != g2)).sum())
    return stats


def summarize(period, venue, minutes, group, references):
    # Use the original sampling grid, including when inspecting a shorter incident.
    for sample, ref in references.items():
        stride = {'all': 1, 'sparse': minutes//5, 'separate': None}[sample]
        if stride is None:
            part = group.loc[group.separate]
        else:
            part = group.loc[(group.slot-1) % stride == 0]
        stats = metrics(part, ref)
        yield dict(period=period, venue=venue, minutes=minutes, sample=sample,
                   stride=stride if stride else '', **stats)


def archived():
    holdout = pd.read_csv(HERE/'holdout.csv').set_index(['venue', 'period', 'minutes', 'stride'])
    for venue in original.SYMBOL:
        # All three 90-day comparisons retrain only on the first 275 days.
        old, new = original.fit_prefix(venue)
        light = local.fit(original.archive(venue, CAL), venue)
        assert light['trained_through'] == new['trained_through']
        prefix = (original.archive(venue, original.END), CAL, old, new, light)
        later = (original.extension(venue), D, original.d1.load(venue),
                 original.d6.load(venue), local.load(venue))
        for period, config in [('90d', prefix), ('dec18-28', later)]:
            for minutes, group in offline(venue, *config):
                refs = {s: holdout.loc[venue, period, minutes, stride]
                        for s, stride in [('all', 1), ('sparse', minutes//5)]}
                yield from summarize(period, venue, minutes, group, refs)


def short_windows(stream, comparison):
    command = ['node', 'diagnose.mjs', '--g2', str(stream.resolve())]
    if comparison:
        command.append(str(comparison.resolve()))
    raw = json.loads(subprocess.check_output(command, cwd=HERE))
    base = json.loads((HERE/'diagnostics.json').read_text())
    research = base['research']
    recent, history = (pd.DataFrame(raw[key]) for key in ('recent', 'historical'))
    groups = [('dec30', recent, base['close_to_close']['periods']),
              ('d5', history, research['periods']),
              ('d5-last120', history[history.slot >= 121], research['last_120']),
              ('d5-run49', history[history.slot.between(115, 163)], [research['slots_115_163']])]
    for period, data, source in groups:
        for row in source:
            minutes = row['minutes']
            group = data[data.h == minutes]
            refs = {k: row[k] for k in ('all', 'sparse', 'separate') if k in row}
            yield from summarize(period, 'okx', minutes, group, refs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stream', type=Path)
    parser.add_argument('--comparison', type=Path)
    parser.add_argument('--out', type=Path, default=HERE/'G2.csv')
    args = parser.parse_args()
    short = list(short_windows(args.stream, args.comparison))
    result = pd.DataFrame([*archived(), *short])
    assert len(result) == 51
    result.to_csv(args.out, index=False)
    print(result[result['sample'] == 'all'][[
        'period', 'venue', 'minutes', 'n', 'd1_hits', 'd6_hits', 'l1_hits',
        'g2_calls', 'g2_hits', 'g2_d1_hits', 'g2_corrected', 'g2_broken'
    ]].to_string(index=False))
