"""Freeze both venues after development. No evaluation inputs are read."""
import argparse
import json
from pathlib import Path
from d5_model import (D, HORIZONS, HERE, VERSION, d1, np, pd, design, cutoffs, sides)
from develop import candidates, select
from comparisons import archive, SHA


def fit(b, chosen):
    x = design(b)
    weight = candidates(x, b.close.to_numpy(), 0, len(b))[chosen]
    # One portable head per horizon, including all normalization.
    score = x.iloc[-30*D:].to_numpy() @ weight
    return list(x), weight, cutoffs(score)


def freeze(development, destination):
    chosen = select(pd.read_csv(development))
    destination.mkdir(parents=True, exist_ok=False)
    for venue in ('okx','bn'):
        b = archive(venue)
        if b.t.iat[-1] != d1.CUTOFF:
            raise ValueError('training cutoff')
        columns, w, cuts = fit(b,chosen)
        path = destination/f'{venue}.json'
        d1.save(path, dict(version=VERSION, venue=venue, symbol=d1.SYMBOL[venue], model=chosen,
                          trained_through=d1.CUTOFF, horizons=HORIZONS, features=columns,
                          coef=w.T.tolist(), cuts=cuts.tolist(), source=SHA[venue],
                          development=d1.digest(development)))
        print(venue, chosen, d1.digest(path), cuts)
    d1.save(destination/'lock.json', {f.name:d1.digest(f) for f in destination.glob('*.json')})


def load(venue, folder=HERE/'weights'):
    lock = json.loads((folder/'lock.json').read_bytes())
    path = folder/(venue+'.json')
    if d1.digest(path) != lock[path.name]:
        raise ValueError('changed D5 files')
    model = json.loads(path.read_bytes())
    if (model['venue'] != venue or model['version'] != VERSION or model['symbol'] != d1.SYMBOL[venue]
            or model['source'] != SHA[venue] or model['trained_through'] != d1.CUTOFF
            or model['horizons'] != list(HORIZONS) or np.shape(model['coef'])!=(3,62)
            or np.shape(model['cuts'])!=(3,) or min(model['cuts']) <= 0
            or not np.isfinite(model['coef']).all() or not np.isfinite(model['cuts']).all()):
        raise ValueError('invalid D5 weights')
    return model


def predict(model, bars):
    if len(bars)!=D+1 or bars.t.iloc[-1] <= model['trained_through']:
        raise ValueError('invalid or pre-cutoff D5 input')
    x = design(bars)
    if list(x) != model['features']:
        raise ValueError('wrong D5 schema')
    score = x.iloc[-1].to_numpy() @ np.asarray(model['coef']).T
    return dict(version=VERSION, directions=sides(score).tolist(), scores=score.tolist(),
                strong=(np.abs(score)>=model['cuts']).tolist())


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('development',type=Path)
    p.add_argument('destination',type=Path)
    a = p.parse_args()
    freeze(a.development,a.destination)
