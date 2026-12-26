"""Portable RG06–08 replay from the published tables. Does not fetch or claim to verify raw archives."""
from pathlib import Path
import json

import pandas as pd

from spot.judgment import predictions, read_pinned, WAVES
from spot.prints.fit import fit
from spot.prints.effects import breakdown, revisions, limits, resample
from spot.prints.score_v2 import archive_changes, COMPRESSED
from spot.quality.reconcile import scores
from spot.mismatch.windows import sensitivity, wave_exposure
from spot.source import HERE, ROOT, TEST, require, pinned

P = HERE/'prints'
Q = HERE/'quality'
U = HERE/'mismatch'


def compare(v, path):
    expected = pd.read_csv(path, float_precision='round_trip')
    pd.testing.assert_frame_equal(v.reset_index(drop=True), expected, check_dtype=False,
                                  check_exact=False, atol=2.e-9, rtol=2.e-10)


def run():
    raw = pd.read_csv(P/'locked/inputs.csv')
    train = pd.read_csv(pinned('tape/locked/train.csv'))
    ans, model = fit(raw, train)
    require(model == json.loads((P/'locked/coef.json').read_text()), 'fit drift')
    compare(ans, P/'locked/decisions.csv')
    waves = read_pinned(ROOT/'observed/primary_waves.csv.gz', WAVES)
    f = predictions(HERE/'locked').merge(ans, on=['t','G'], validate='1:1')
    q = pd.read_csv(P/'results/quote.csv.gz', float_precision='round_trip')
    group, data = breakdown(f, q, waves[waves.touch >= TEST].reset_index(drop=True))
    data['flips'], data['rejected'] = revisions(group)
    data['intervals'], data['stability'] = resample(data['monthly'])
    data['boundary'] = limits(group)
    data['sources'] = archive_changes(f, group, pd.read_csv(P/'results/compare_quotes.csv.gz'))
    for k, frame in data.items():
        compare(frame, P/('results/'+k+('.csv.gz' if k in COMPRESSED else '.csv')))
    evidence = pd.read_csv(Q/'locked/evidence.csv')
    require(evidence.t.equals(raw.t) and evidence['asof'].equals(raw.t+120000), 'stamp drift')
    ok = evidence.filter(like='_delta_').eq(0).all(axis=1)
    require(ok.equals(evidence.status.eq('ok')), 'unexpected comparison')
    recomputed = scores(raw, ok, model)
    recomputed['before'] = ans.usable
    recomputed['transition'] = ans.usable.map({0:'restored',1:'both'})
    compare(recomputed, Q/'locked/decisions.csv')
    exposure = pd.read_csv(U/'results/exposure.csv.gz')
    compare(sensitivity(exposure), U/'results/sensitivity.csv')
    compare(wave_exposure(U/'daily',pd.read_csv(U/'results/exceptions.csv')), U/'results/waves.csv')
    print('RG06 models and',len(data),'tables, RG07 decisions and RG08 bounds match published data.')


if __name__ == '__main__':
    run()
