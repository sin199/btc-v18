"""Paired historical direction diagnostic. No threshold selection or new training span.

Historical close proxies only. G2 defines the exact cohort for every alternative.
The last hour is shared as the outcome buffer for all horizons (as in G2.csv).
"""
import argparse
from pathlib import Path
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--d6', type=Path, default=Path(__file__).resolve().parents[2] / 'd6')
parser.add_argument('--out', type=Path, default=Path(__file__).with_suffix('.csv'))
args = parser.parse_args()
sys.path.insert(0, str(args.d6.resolve()))
import evaluate as ev
import check_g2
import local
import numpy as np
import pandas as pd


def paired(venue, refs):
    # Refit only on 275 days; retain the original training-label cutoff.
    old, independent = ev.fit_prefix(venue)
    light = local.fit(ev.archive(venue, ev.CAL), venue)
    assert independent['trained_through'] == light['trained_through']
    tape = ev.archive(venue, ev.END)
    assert light['trained_through'] < tape.t.iat[ev.CAL]
    frames = check_g2.offline(venue, tape, ev.CAL, old, independent, light)
    x = tape.iloc[ev.CAL-ev.D:-ev.H].reset_index(drop=True)
    d6 = ev.d6.predict(x, independent)[ev.D:]
    start = np.arange(ev.CAL, ev.END-ev.H)
    close = tape.close.to_numpy()
    for j, (minutes, table) in enumerate(frames):
        np.testing.assert_array_equal(table.t, tape.t.to_numpy()[start])
        np.testing.assert_array_equal(table.d6, np.sign(d6[:, j]))
        ret = (close[start + minutes//5]/close[start] - 1) * 10000
        np.testing.assert_array_equal(table.actual, np.sign(ret))
        for sample, stride in [('all', 1), ('sparse', minutes//5)]:
            rows = table.iloc[::stride]
            idx = rows.index[rows.g2 != 0].to_numpy()
            a = table.loc[idx]
            g2, d1, trend, y = (a[k].to_numpy() for k in ['g2', 'd1', 'prior', 'actual'])
            weak = (g2 != d1) & (a.d6.to_numpy() == g2) & (np.abs(d6[idx, j]) < independent['cuts'][j])
            assert (a.l1 == g2).all()
            switched = np.where(weak, d1, g2)
            gross = ret[idx]
            # Flat next prices count wrong for either direction. A flat previous
            # hour counts as a momentum miss; retain it in the common denominator.
            row = dict(venue=venue, minutes=minutes, sample=sample, stride=stride,
                       slots=len(rows), issued=len(idx), flat=int((y==0).sum()),
                       prior_flat=int((trend==0).sum()), against_hour=int((g2*trend<0).sum()),
                       weak_n=int(weak.sum()), weak_hits=int((weak & (g2==y)).sum()),
                       fixed=int((weak & (d1==y)).sum()), broken=int((weak & (g2==y)).sum()))
            for name, side in [('g2', g2), ('d1', d1), ('momentum', trend),
                               ('switch', switched), ('inverse', -g2)]:
                row[name+'_hits'] = int((side*y>0).sum())
                # Exclude funding. For a flat prior hour momentum has no sign,
                # so omit its return column rather than book a fictitious trade.
                if name != 'momentum':
                    row[name+'_net14_bp'] = round(float((gross*side).mean() - 14), 4)
            assert row['switch_hits'] == row['g2_hits'] + row['fixed'] - row['broken']
            assert row['inverse_hits'] == row['issued'] - row['flat'] - row['g2_hits']
            ref = refs.loc[venue, minutes, sample]
            for actual, archived in [('slots','n'), ('issued','g2_calls'), ('flat','g2_flat'),
                                     ('g2_hits','g2_hits'), ('d1_hits','g2_d1_hits'),
                                     ('momentum_hits','g2_trend')]:
                if row[actual] != ref[archived]:
                    raise ValueError((venue, minutes, sample, actual, row[actual], ref[archived]))
            yield row


refs = pd.read_csv(args.d6 / 'G2.csv').query("period == '90d'").set_index(['venue','minutes','sample'])
result = pd.DataFrame([row for venue in ('bn','okx') for row in paired(venue, refs)])
assert len(result) == len(refs) == 12
result.to_csv(args.out, index=False)
print(result.to_string(index=False))
