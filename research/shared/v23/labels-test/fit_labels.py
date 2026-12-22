"""Change only labels on the rolling training grid. Predict on the old alert calendar."""
import json
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor

HERE = Path(__file__).resolve().parent
LEAD = HERE.parent/'lead'
sys.path.insert(0, str(LEAD))
import forecast as original
from forecast import (GROUPS, D, H, STEP, GZIP, market, np, pd, clocks, rate, read,
                      digest, fit_head, classify)

TARGETS = ('wave', 'window', 'expiry')


def pin(*names):
    if not __debug__:
        raise RuntimeError('Assertions required')
    original.previous('CALLS', 'RESULTS')
    for folder, names_here in [(LEAD, ('FORECASTS', 'RESULTS', 'RECEIPT', 'AUDIT')),
                               (HERE, ('INPUTS', *names))]:
        for stage in names_here:
            subprocess.run(['sha256sum', '--quiet', '-c', stage+'.sha256'], cwd=folder, check=True)


def label_history(ticks, j):
    # Surface labels using the same first-touch and repricing implementation as lead.
    labels = []
    for ids in np.array_split(j, 6):
        first = classify(ticks, ids, 0, 11)[0]
        next_open = classify(ticks, ids, 1, 11)[0]
        labels.append(np.where(first == next_open, first, 0))
    k = (j+1)*5
    expiry = np.sign(ticks[k+59, 3].astype(np.int64)-ticks[k+1, 0])
    return {'window': np.concatenate(labels), 'expiry': expiry}


def trial(group):
    venue, year, out = group
    bars, ticks, valid, x = market(venue, year)
    a = clocks(bars, x)
    ready = np.isfinite(a.values).all(axis=1)
    prior = read(LEAD/'predictions/calls.csv.gz')
    f = prior.loc[(prior.venue == venue) & (prior.year == year) & prior.old].copy()
    parts, audits = [], []
    days = range(275, len(a)//D, 30)
    last = (days[-1]-60)*D
    known = np.flatnonzero(valid[:last-H] & ready[:last-H])
    label_arrays = label_history(ticks[:last*5], known)
    for day in days:
        retained = f[f.block == day]
        j = retained.j.to_numpy()
        assert len(j) and ready[j].all() and (j >= day*D).all()
        part = retained[['venue','year','block','j','t','dual','hour']].copy()
        start, end = (day-275)*D, (day-60)*D
        train_idx = known[(known >= start) & (known+H < end)]
        assert train_idx[-1]+H+60*D < j.min()
        fit_path = LEAD/'predictions/models'/f'{venue}-{year}-{day}.json'
        wave = json.loads(fit_path.read_text())
        assert wave['features'] == list(a) and (wave['first'], wave['last']) == (train_idx[0], train_idx[-1])
        models = {'wave': wave}
        for name in TARGETS[1:]:
            y = label_arrays[name][np.searchsorted(known, train_idx)]
            models[name] = dict(name=name, features=list(a), start=start, split=end, day=day,
                                first=int(train_idx[0]), last=int(train_idx[-1]), train_hash=digest(train_idx,y),
                                heads={str(s): fit_head('boost', a.values[train_idx], (y == s).astype(int),
                                                         a.values[j]) for s in (1,-1)})
        for name, model in models.items():
            p = rate(model, a.iloc[j])
            side = np.sign(p[:,0]-p[:,1]).astype(int)
            part[name] = np.where(side, side, retained.dual)
            part[name+'_up'], part[name+'_down'] = p.T
            assert all(head['samples'] == len(train_idx) for head in model['heads'].values())
            audits.append(dict(venue=venue, year=year, day=day, model=name, n_train=len(train_idx),
                               up=model['heads']['1']['positive'], down=model['heads']['-1']['positive'],
                               first=model['first'], last=model['last'], train_hash=model['train_hash']))
            if name != 'wave':
                path = out/'models'/f'{venue}-{year}-{day}-{name}.json'
                path.write_text(json.dumps(model, sort_keys=True, separators=(',', ':'), allow_nan=False)+'\n')
        np.testing.assert_array_equal(part.wave, retained.signal)
        np.testing.assert_allclose(part[['wave_up','wave_down']], retained[['up','down']], atol=0, rtol=0)
        parts.append(part)
    g = pd.concat(parts, ignore_index=True)
    assert len(f) == len(g) and g.j.is_unique and g.j.is_monotonic_increasing
    print(venue, year, len(g), 'fixed alerts', flush=True)
    return g, audits


def run(out):
    pin()
    (out/'models').mkdir(parents=True, exist_ok=False)
    with ProcessPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(trial, [(k,y,out) for k,y in GROUPS]))
    g = pd.concat([r[0] for r in rows], ignore_index=True)
    assert len(g) == 6087 and not g.duplicated(['venue','t']).any()
    g.to_csv(out/'calls.csv.gz', index=False, compression=GZIP)
    pd.DataFrame([part for _, audit in rows for part in audit]).to_csv(out/'training.csv', index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
