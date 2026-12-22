"""Regenerate raw A1 candidates and replay causal daily budgets. No outcome reads."""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'reclaim'
sys.path.insert(0, str(PRIOR))
import tape_reclaim as src
from tape_reclaim import markets, read, np, pd, D, STEP, H, MINUTE, gather
from model import clocks, rate, inputs
from model_flow import direction, PRICE
from venues import tape
from balance import load

GROUPS = [(k, y) for k in ('okx', 'bn') for y in range(2022, 2027)]
START = 275*D
POLICIES = ['old', 'pace', 'gap']


def pinned(*stages):
    src.verify('DATA', 'FORECASTS', 'TRANSFER')
    for stage in ['INPUTS', *stages]:
        subprocess.run(['sha256sum', '--quiet', '-c', stage+'.sha256'], cwd=HERE, check=True)


def market(k, y):
    if k == 'bn' and y < 2026:
        b, m, v, _, x = tape(k, y)
    else:
        b, m, v, _, x = markets.market(k, y)
    assert len(m) == len(b)*5 and len(v) == len(b)-H and len(x) == len(b)
    assert len(b) == D*(365 if y == 2026 else 635) and b.t.diff().dropna().eq(STEP).all()
    return b, m, v, x


def frozen():
    a = read(PRIOR/'forecasts/calls.csv')
    b = read(PRIOR/'extension_calls.csv')
    cols = ['venue', 'year', 't', 'j', 'dual', 'a1', 'hour']
    f = pd.concat([a[a.year >= 2022][cols], b[cols]], ignore_index=True)
    assert len(f) == 6087 and not f.duplicated(['venue', 't']).any()
    return f


def tree(k, y):
    if y >= 2024:
        return load(y, k)[0]['A1']
    return json.loads((markets.TIMING/'forecasts/weights'/f'{k}-{y}.json').read_text())


def weights(k, y, day):
    if k == 'okx' or y == 2026:
        folder, key = src.SKEW, 'price'
    elif y < 2024:
        folder, key = markets.TIMING, None
    else:
        folder, key = gather.HERE, 'original'
    rec = json.loads((folder/'forecasts/weights'/f'{k}-{y}-{day}.json').read_text())
    fit = rec[key] if key else rec
    head = {v: fit[v] for v in ('mean', 'scale', 'coef', 'bias', 'counts')}
    for key in ('coef', 'bias', 'counts'):
        head[key] = head[key][:2]
    assert (fit if 'last' in fit else rec)['last']+H < (day-60)*D
    return head


def schedule(indices, y, rule):
    """Window boundaries consume quota before being masked, consistent with earlier A1."""
    assert rule in POLICIES
    last, current, used = -6, -1, 0
    result = []
    for j in indices:
        day, bar = divmod(int(j), D)
        if day != current:
            current, used = day, 0
        cap = {'gap': D, 'old': 3, 'pace': 1+bar//96}[rule]
        if j-last < 6:
            state = 'cooldown'
        elif used >= cap:
            state = 'daily' if used >= 3 else 'reserve'
        else:
            state = 'sent'
            last, used = j, used+1
        if y in (2024, 2025) and any(t*D-H <= j < t*D for t in (365, 455)):
            state = 'boundary'
        result.append(state)
    return result


def generate(k, y, b, x):
    model = tree(k, y)
    a = clocks(b, x)
    assert list(a) == model['features']
    ready = np.isfinite(a.values).all(1)
    i = np.flatnonzero(ready & (b.index >= START) & (b.index < len(b)-H))
    p = rate(model, a.iloc[i])/model['cuts']
    above = (p.max(1) >= 1) & (p[:, 0] != p[:, 1])
    j = i[above]
    side = np.sign(p[above, 0]-p[above, 1]).astype(int)
    g = pd.DataFrame(dict(venue=k, year=y, t=b.t.values[j], j=j, a1=side,
          hour=np.where(x.ret12.values[j] == 0, side, np.sign(x.ret12.values[j])).astype(int),
          block=275+30*((j//D-275)//30)))
    g['dual'] = 0
    for day, part in g.groupby('block'):
        fit = weights(k, y, day)
        votes, _ = direction(fit, x[PRICE].values[part.j], part.a1.values)
        g.loc[part.index, 'dual'] = votes
    assert g.dual.abs().eq(1).all()
    for rule in POLICIES:
        g[rule] = schedule(j, y, rule)
    return g


def run(out):
    pinned()
    original = frozen()
    records = []
    for k, y in GROUPS:
        b, _, _, x = market(k, y)
        g = generate(k, y, b, x)
        old = original[(original.venue == k) & (original.year == y)]
        np.testing.assert_array_equal(g.loc[g.old == 'sent', old.columns], old)
        print(k, y, len(g), (g[POLICIES] == 'sent').sum().tolist(), flush=True)
        records.append(g)
    data = pd.concat(records, ignore_index=True)
    assert data.t.notna().all() and not data.duplicated(['venue','t']).any()
    data.to_csv(out, index=False, compression={'method': 'gzip', 'mtime': 0})


if __name__ == '__main__':
    run(Path(sys.argv[1]))
