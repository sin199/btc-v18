"""Lock decisions for both replay periods. Evaluation minute tapes are not loaded."""
from pathlib import Path
import os
import sys
import json

HERE = Path(__file__).resolve().parent
V23 = HERE.parent
os.environ['X1_RESEARCH'] = str(HERE.parents[2])
sys.path[:0] = [str(V23/'s10/x1'), str(V23/'supervised')]
import x1
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from core import START, TRAIN, CAL, END, STEP, D, COLS, archive, validate
from events import labels, M

VENUES = ('bn', 'okx')


def design(b):
    validate(b)
    c, h, l = b.close, b.high, b.low
    r = np.log(c).diff()*1e4
    span = (h-l).clip(lower=.01)
    prev = sum(b.volume.shift(D*k) for k in range(1, 21))/20
    shared = dict(volume=np.log(b.volume/prev), wick=(h-l-(b.open-c).abs())/span)
    signed = dict(shadow=(b.open+c-h-l)/span)
    phase = b.t//STEP % D * (2*np.pi/D)
    shared.update(sin=np.sin(phase), cos=np.cos(phase), weekend=(b.t//86400000+3)%7 >= 5)
    for n in (3, 6, 12, 36, 72, D):
        change = r.rolling(n).sum()
        path = r.abs().rolling(n).sum().clip(lower=.01)
        top, low = h.rolling(n).max(), l.rolling(n).min()
        shared[f'vol{n}'] = np.sqrt(r.pow(2).rolling(n).mean())
        shared[f'run{n}'] = change.abs()/path
        signed[f'ret{n}'] = change
        signed[f'eff{n}'] = change/path
        signed[f'loc{n}'] = (2*c-top-low)/(top-low).clip(lower=.01)
    a, z = pd.DataFrame(shared), pd.DataFrame(signed)
    return np.stack([pd.concat([a, s*z], axis=1).to_numpy(float) for s in (1,-1)]), [*a,*z]


def emit(scores, threshold):
    out = np.zeros(scores.shape[1], dtype=np.int8)
    end = -1
    for i in np.flatnonzero((scores.max(0) >= threshold) & (scores[0] != scores[1])):
        if i > end:
            out[i] = 1 if scores[0,i] > scores[1,i] else -1
            end = i+6
    return out


def fit(v, b):
    _, minutes = x1.read(v)
    t = b.t.to_numpy()
    y, good = labels(minutes, t[:CAL])
    train = (t[:CAL]+145*M <= t[TRAIN]) & good & (np.arange(CAL) >= 20*D)
    cal = (t[:CAL] >= t[TRAIN]) & (t[:CAL]+145*M <= t[CAL]) & good
    assert t[:CAL][train][-1]+145*M <= t[:CAL][cal][0]
    x, columns = design(b)
    raw = x[:, :CAL][:, train].reshape(-1, len(columns))
    mean, scale = raw.mean(0), raw.std(0)
    assert (scale > 0).all() and np.isfinite(x[:, 20*D:]).all()
    z = ((x-mean)/scale).clip(-5,5)
    target = np.r_[y[train] == 1, y[train] == -1]
    model = LogisticRegression(C=.001, max_iter=500, tol=1e-9).fit(
        z[:, :CAL][:, train].reshape(raw.shape), target)
    assert model.n_iter_[0] < 500
    scores = z @ model.coef_[0] + model.intercept_[0]
    cut = np.quantile(scores[:, :CAL][:, cal].max(0), .95)
    state = dict(columns=columns, mean=mean.tolist(), scale=scale.tolist(),
                 coef=model.coef_[0].tolist(), intercept=model.intercept_[0],
                 threshold=cut, train_n=int(train.sum()), cal_n=int(cal.sum()),
                 positive=int(target.sum()), last_train=int(t[:CAL][train][-1]),
                 last_cal=int(t[:CAL][cal][-1]))
    return state, emit(scores, cut), scores


def decisions(v, model):
    b = pd.concat([archive(v, END), pd.read_csv(V23/f'd8/flow/inputs/{v}.csv.gz',
                   usecols=COLS, float_precision='round_trip')], ignore_index=True)
    model[v], vote, score = fit(v, b)
    f = pd.DataFrame(dict(t=b.t, O12=vote, up_logit=score[0], down_logit=score[1],
                          trend=np.sign(b.close.diff(12)))).set_index('t')
    grid = pd.read_csv(V23/'t9/locked.csv.gz')
    old = pd.read_csv(HERE.parents[2]/'codex-b/versions/results/decisions.csv.gz')
    old = old[old.venue == v].copy()
    old.index = START+(old.i+1)*STEP
    old = old[['V15','Radar','V17.1','R15x','R17x','V16']]
    new = pd.read_csv(HERE/f'{v}.csv', index_col='t').rename(columns={
        'v15':'V15','radar':'Radar','v17':'V17.1'})
    for p, ref in [('90d', old), ('recent', new)]:
        part = grid[(grid.period == p) & (grid.venue == v) & (grid.h == 30)]
        assert (np.diff(part.t) == STEP).all()
        # Reserve the last five grid points. Both panels have at least T+85 left.
        t = part.t.iloc[:-5].to_numpy()
        r = ref.loc[t].dropna(axis=1, how='all').astype(int).copy()
        assert not ((r.V15 != 0) & (r.Radar != 0)).any()
        r['Union'] = r.V15+r.Radar
        w = part.w.to_numpy()
        r['W'] = np.where(w != np.r_[0, w[:-1]], w, 0)[:-5]
        r = r.join(f.loc[t])
        r['trend'] = r.trend.astype(int)
        assert not r.isna().any().any()
        r.index.name = 't'
        yield r.reset_index().assign(venue=v, period=p)


def save(frame, path):
    frame.to_csv(path, index=False, float_format='%.12g',
                 compression={'method':'gzip', 'mtime':0})


def main(dest):
    model = {}
    out = pd.concat([g for v in VENUES for g in decisions(v, model)], ignore_index=True)
    dest.mkdir(parents=True, exist_ok=True)
    (dest/'model.json').write_text(json.dumps(model, allow_nan=False, indent=2)+'\n')
    save(out, dest/'locked.csv.gz')
    print(out.groupby(['period','venue']).agg({'t':'size', 'O12':lambda v: v.ne(0).sum()}))


if __name__ == '__main__':
    main(Path(sys.argv[1]) if len(sys.argv)>1 else HERE)
