"""Rolling side-specific models for a ten-minute warning before a group's first touch."""
import hashlib
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
WAVE = HERE.parent/'wave'
sys.path.insert(0, str(WAVE))
from clocks_wave import (np, pd, GROUPS, START, MINUTE, H, D, STEP, read, market, tree,
                         clocks, weights, rate, PRICE, direction, pinned as previous)
from waves import cluster
from label import classify
from model import fit_head

SIDES = (1, -1)
GZIP = dict(method='gzip', mtime=0)


def pin(*names):
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    previous('CALLS', *(['RESULTS', 'AUDIT'] if names else []))
    for name in ('INPUTS', *names):
        subprocess.run(['sha256sum', '--quiet', '-c', name+'.sha256'], cwd=HERE, check=True)


def digest(indices, labels):
    rows = np.column_stack([indices, labels]).astype('<i4')
    return hashlib.sha256(rows.tobytes()).hexdigest()


def truth(m, ids):
    # m explicitly ends before calibration. Compute wave membership before dropping cold features.
    if not len(ids):
        return np.zeros(0, dtype=np.int8)
    _, first, side, close, _ = classify(m, ids, 0, 0)
    keep = (side != 0) & (side == close)
    jj = ids[keep]
    if not len(jj):
        return np.zeros(len(ids), dtype=np.int8)
    t = (jj+1)*STEP
    waves = pd.DataFrame(dict(side=side[keep], touch=t+first[keep]*MINUTE))
    head = cluster(waves, 30)
    second = classify(m, jj, 1, 11)[0]
    good = (head >= t+11*MINUTE) & (second == side[keep])
    y = np.zeros(len(ids), dtype=np.int8)
    y[keep] = np.where(good, second, 0)
    return y


def train(day, frame, ready, m, valid):
    start = (day-275)*D
    split = (day-60)*D
    ids = np.flatnonzero(valid[start:split-H])+start
    truth_all = truth(m[:split*5], ids)
    fit = ids[ready[ids]]
    y = truth_all[ready[ids]]
    cal = np.flatnonzero(ready[split:day*D-H])+split
    assert start <= fit.min() and fit.max()+H < split <= cal.min() and cal.max()+H < day*D
    a, c = frame.values[fit], frame.values[cal]
    heads = {str(s): fit_head('boost', a, (y == s).astype(int), c) for s in SIDES}
    model = dict(name='lead', features=list(frame), heads=heads, day=day, start=start,
                 split=split, first=int(fit[0]), last=int(fit[-1]), last_cal=int(cal[-1]),
                 n_cal=len(cal), train_hash=digest(fit, y))
    model['cuts'] = np.quantile(rate(model, frame.iloc[cal]), .98, axis=0).tolist()
    return model


def admit(j, new, old, year, capped):
    """Exclusive of backfills. Masked slots consume daily space but no cumulative credit."""
    credit = 0
    used, date, last = 0, -1, -6
    states = []
    for i, want, earned in zip(j, new, old, strict=True):
        credit += int(earned)
        day, bar = divmod(int(i), D)
        if day != date:
            date, used = day, 0
        if not want:
            state = 'none'
        elif i-last < 6:
            state = 'cooldown'
        elif used >= 3:
            state = 'daily'
        elif capped and credit == 0:
            state = 'budget'
        else:
            state = 'sent'
            used += 1
            last = i
            if year in (2024, 2025) and day in (364, 454) and bar >= D-H:
                state = 'boundary'
            elif capped:
                credit -= 1
        assert credit >= 0
        states.append(state)
    return states


def issue(group):
    k, year, out = group
    b, m, valid, x = market(k, year)
    a = clocks(b, x)
    ready = np.isfinite(a.values).all(1)
    oldmodel = tree(k, year)
    old = read(WAVE/'calls.csv.gz')
    old = old[(old.venue == k) & (old.year == year)]
    sent = old[old.old == 'sent']
    parts = []
    for day in range(275, len(b)//D, 30):
        model = train(day, a, ready, m, valid)
        (out/'models'/f'{k}-{year}-{day}.json').write_text(
            json.dumps(model, sort_keys=True, separators=(',', ':'), allow_nan=False)+'\n')
        lo = day*D
        j = np.flatnonzero(ready[lo:min(lo+30*D, len(b)-H)])+lo
        p = rate(model, a.iloc[j])
        ratio = p/model['cuts']
        new = (ratio.max(1) >= 1) & (ratio[:, 0] != ratio[:, 1])
        on = np.isin(j, sent.j.values)
        ix = new | on
        ids = j[ix]
        if not len(ids):
            continue
        p = p[ix]
        ref = rate(oldmodel, a.iloc[ids])/oldmodel['cuts']
        h = np.sign(x.ret12.values[ids]).astype(int)
        backup = np.where(h == 0, 1, h)
        a1 = np.where(ref[:, 0] == ref[:, 1], backup, np.sign(ref[:, 0]-ref[:, 1])).astype(int)
        dual, _ = direction(weights(k, year, day), x[PRICE].values[ids], a1)
        side = np.where(p[:, 0] == p[:, 1], dual, np.sign(p[:, 0]-p[:, 1])).astype(int)
        parts.append(pd.DataFrame(dict(venue=k, year=year, block=day, j=ids, t=b.t.values[ids],
                        up=p[:, 0], down=p[:, 1], signal=side, dual=dual, hour=backup,
                        raw=new[ix], old=on[ix])))
    g = pd.concat(parts, ignore_index=True)
    cols = ['j', 't', 'dual']
    np.testing.assert_array_equal(g.loc[g.old, cols], sent[cols])
    for name in ('lead', 'free'):
        g[name] = admit(g.j, g.raw, g.old, year, name == 'lead')
    assert (g.lead.eq('sent').cumsum() <= g.old.cumsum()).all()
    print(k, year, 'old/raw/lead/free', sum(g.old), sum(g.raw),
          sum(g.lead == 'sent'), sum(g.free == 'sent'), flush=True)
    return g


def run(out):
    pin()
    (out/'models').mkdir(exist_ok=False, parents=True)
    with ProcessPoolExecutor(max_workers=3) as pool:
        g = pd.concat(pool.map(issue, [(k, y, out) for k, y in GROUPS]), ignore_index=True)
    assert g.old.sum() == 6087 and not g.duplicated(['venue', 't']).any()
    g.to_csv(out/'calls.csv.gz', index=False, compression=GZIP)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
