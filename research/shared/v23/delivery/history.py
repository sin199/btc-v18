"""Match the live side counter to a separate binary-search audit of archived bars."""
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
D6 = HERE.parent / 'd6'
sys.path.insert(0, str(D6))
import check_g2 as study  # noqa: E402

base = study.original
HASH = {
    'bn': ('binance.bin', 'b6459caaea1f3a2dd162b1b13cc083129e080229901d9a81e201bd9b0fa3ee5f'),
    'okx': ('okx.bin', '5c453132c79422a9dd58ff3800177fc7affdaddfd93f758fbc6e97681c538e82'),
}


def spaced(t, given):
    candidates = t[given]
    picked = []
    pos = 0
    while pos < len(given):
        i = given[pos]
        picked.append(i)
        pos = np.searchsorted(candidates, t[i] + 3600000)
    return np.array(picked, dtype=int)


def verify(venue):
    file, digest = HASH[venue]
    assert base.digest(HERE.parents[2] / file) == digest
    old, new = base.fit_prefix(venue)
    light = study.local.fit(base.archive(venue, base.CAL), venue)
    bars = base.archive(venue, base.END)
    assert new['trained_through'] == light['trained_through'] == bars.t.iloc[base.CAL-1]
    tables = dict(study.offline(venue, bars, base.CAL, old, new, light))
    minutes = list(tables)
    assert minutes == [30, 45, 60]
    idx = np.arange(base.CAL, base.END - base.H)
    t = bars.t.to_numpy()[idx]
    assert len(t) == 25908
    for table in tables.values():
        np.testing.assert_array_equal(t, table.t)
    close = bars.close.to_numpy()
    def get(k):
        return np.column_stack([row[k].to_numpy() for row in tables.values()])
    g, d = get('g2'), get('d1')
    delayed = np.column_stack([
        np.sign(np.r_[close, np.nan][idx+1+h//5]-close[idx+1]) for h in minutes])
    late_json = np.where(np.isnan(delayed), None, delayed).tolist()
    series = list(zip(t.tolist(), tables[30].prior.tolist(), d.tolist(), get('d6').tolist(),
                      get('l1').tolist(), g.tolist(), get('actual').tolist(), late_json))
    payload = dict(venue=venue, series=series, minutes=minutes, end=int(bars.t.iloc[-1]))
    js = json.loads(subprocess.check_output(
        ['node', str(HERE/'review_history.mjs')], input=json.dumps(payload, allow_nan=False), text=True))
    refs = pd.read_csv(D6 / 'G2.csv').query('period=="90d" and sample=="all"').set_index(['venue','minutes'])
    for j,h in enumerate(minutes):
        ref = refs.loc[venue,h]
        assert (len(t), t[0], t[-1]) == (ref.n, ref.first_t, ref.last_t)
        given = np.flatnonzero(g[:,j])
        assert len(given) == ref.g2_calls
        for mode, kept in [('all', given), ('spaced', spaced(t, given))]:
            for field, shift in [('move', 0), ('late', 1)]:
                counts = js[field][j][mode]
                if not shift and mode == 'all':
                    assert counts['long']['correct'] == ref.g2_up_hits
                    assert counts['short']['correct'] == ref.g2_down_hits
                    assert sum(x['d1'] for x in counts.values()) == ref.g2_d1_hits
                for side, sign in [('long', 1), ('short', -1)]:
                    view = kept[g[kept,j] == sign]
                    ok = view[idx[view]+shift+h//5 < len(close)]
                    start = idx[ok] + shift
                    a, b = close[start], close[start+h//5]
                    actual = np.sign(b-a)
                    summary = dict(issued=len(view), verified=len(ok), missing=len(view)-len(ok),
                                   pending=0, withdrawn=0, correct=int(sum(actual == sign)),
                                   d1=int(sum(actual == d[ok,j])))
                    assert counts[side] == summary, (venue,h,field,mode,side,counts[side],summary)
                    yield dict(venue=venue, minutes=h, sample=mode, side=side,
                               delay_min=shift*5, slots=len(t), skipped=len(t)-len(given),
                               **summary, hits_pct=round(100*summary['correct']/len(ok), 3),
                               net14_ex_funding_bp=round(float(np.mean((b/a-1)*sign)*10000)-14, 4))


if __name__ == '__main__':
    if not __debug__:
        raise ValueError('Keep assertions enabled')
    np.testing.assert_array_equal(spaced(np.arange(40)*300000, np.array([2,4,14,19,29])), [2,14,29])
    rows = [row for venue in HASH for row in verify(venue)]
    assert len(rows) == 48
    pd.DataFrame(rows).to_csv(sys.stdout, index=False)
