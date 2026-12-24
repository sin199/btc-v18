"""One fixed D3 correction. Fit logits on trailing moves without retrieving any outcomes."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import d2
from d2 import d1, np, pd
from ledger import require

VERSION = 'V23-D3'
MOVES = [f'move{n}' for n in d2.WINDOWS]
PARAMS = HERE/'projection.json'


def logits(x, model):
    require(list(x) == model['features'], 'wrong D2 input order')
    return x.to_numpy() @ np.array([h['coef'] for h in model['heads']]).T


def fit():
    model = d2.load()
    require(model['archive'] == d1.digest(d2.BASE/'okx.bin'), 'training data changed')
    frame = d2.training_frame()
    x = d2.inputs(frame).iloc[d1.HISTORY:]
    moves, hour, z = x[MOVES].to_numpy(), x.move12.to_numpy(), logits(x, model)
    projection, _, rank, _ = np.linalg.lstsq(moves, z, rcond=None)
    require(rank == len(MOVES), 'rank deficient')
    np.testing.assert_allclose(moves.T @ (z - moves @ projection)/len(x), 0, atol=1e-12)
    scales = abs(hour @ z / (hour @ hour))
    return dict(version=VERSION, parent=d1.digest(d2.WEIGHTS), archive=model['archive'],
                through=int(frame.t.iat[-1]), n=len(x), moves=MOVES, horizons=list(d1.HORIZONS),
                projection=projection.tolist(), scales=scales.tolist())


def load():
    params = json.loads(PARAMS.read_text())
    require(params['version'] == VERSION and params['parent'] == d1.digest(d2.WEIGHTS)
            and params['archive'] == d2.load()['archive'] and params['through'] == d1.CUTOFF
            and params['n'] == d1.END - d1.HISTORY and params['moves'] == MOVES
            and params['horizons'] == list(d1.HORIZONS), 'incorrect parameter provenance')
    matrix, scales = np.array(params['projection']), np.array(params['scales'])
    require(matrix.shape == (len(MOVES), 3) and scales.shape == (3,)
            and np.isfinite(matrix).all() and np.isfinite(scales).all()
            and (scales >= 0).all(), 'invalid parameters')
    return params


def sustained(a, b):
    if a*b <= 0:
        return 0.
    return float(np.copysign(min(abs(a), abs(b)), a))


def predict(frame, parent, fallback, params):
    require(len(frame) == d1.HISTORY + 1, 'D3 requires 289 closed bars')
    x = d2.inputs(frame)
    raw = logits(x.iloc[-1:], parent)[0]
    a, b = float(x.move12.iat[-1]), float(x.move12.iat[-13])
    removal = x[MOVES].iloc[-1].to_numpy() @ np.array(params['projection'])
    leg = np.array(params['scales']) * sustained(a, b)
    score = raw - removal + leg
    require(score.shape == (3,) and np.isfinite(score).all(), 'invalid D3 score')
    sides = np.where(score == 0., fallback, np.where(score > 0., 1, -1))
    return dict(directions=sides.tolist(), logits=score.tolist(), base=raw.tolist(),
                removed=removal.tolist(), added=leg.tolist(), hours=[a, b])


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: python -B candidate.py NEW_FILE.json')
    params = fit()
    with Path(sys.argv[1]).open('x') as out:
        json.dump(params, out, sort_keys=True, indent=2, allow_nan=False)
        out.write('\n')
    print('training inputs', params['n'], 'scales', params['scales'])
