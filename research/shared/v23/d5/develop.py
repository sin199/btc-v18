"""Compare eight hypotheses using only the first two years of public OKX bars."""
import argparse
from pathlib import Path
from d5_model import (D, HORIZONS, d1, np, pd, design, coefficients, cutoffs, labels, sides)
from comparisons import extension, folds, positions, d1_directions, frame


def prior(columns, kind):
    weight = np.zeros((len(columns), 3))
    for j, (a, b, c) in enumerate(((3, 6, 12), (3, 12, 24), (6, 12, 24))):
        for n in (a, b, c):
            weight[columns.index(kind+str(n)),j] = -1/3
    return weight


def candidates(x, close, begin, stop):
    idx, y = labels(close, begin, stop)
    columns = list(x)
    train = x.to_numpy()[idx]
    path = np.zeros((len(columns), 3))
    path[:32] = coefficients(train[:, :32], y, .25)
    response = coefficients(train, y, .25)
    stable = coefficients(train, y, 4)
    recent = coefficients(train[-90*D:], y[-90*D:], 1)
    location = prior(columns, 'loc')
    distance = prior(columns, 'dist')
    mix = .5 * (location + distance)
    def normalized(w):
        return w / np.maximum(np.std(train @ w, axis=0), 1e-8)
    return {'location':location, 'distance':distance, 'path':path, 'response':response,
            'stable':stable, 'recent':recent, 'blend':normalized(mix)+normalized(response),
            'adaptive':normalized(stable)+normalized(recent)}


def scores(data, keys, fold):
    rows = []
    for h, g in data.groupby('h'):
        for name in keys:
            strong = g[name+'_strong'] if name+'_strong' in g else np.ones(len(g), dtype=bool)
            hit = g[name] == g.actual
            rows.append(dict(fold=fold, h=h, name=name, n=len(g), correct=hit.sum(), rate=hit.mean(),
                up=hit[g.actual==1].mean(), down=hit[g.actual==-1].mean(), predicted_up=(g[name]==1).mean(),
                selected=strong.sum(), selected_rate=hit[strong].mean(), selected_d1=(g.d1[strong]==g.actual[strong]).mean(),
                better=(hit & (g.d1!=g.actual)).sum(), worse=(~hit & (g.d1==g.actual)).sum()))
    return rows


def select(table):
    all_rows = table[table.fold.astype(str)=='all'].copy()
    eligible = all_rows[~all_rows.name.isin(['d1','trend','fade','always_up','always_down'])]
    perf = eligible.groupby('name')[['rate','up','down']].mean()
    perf = perf[(perf.up > .5) & (perf.down > .5)]
    if perf.empty:
        raise ValueError('no eligible model on development data')
    folds_only = table[table.fold.astype(str)!='all']
    wins = (folds_only.better > folds_only.worse).groupby(folds_only.name).sum()
    perf['wins'] = wins
    shortlist = perf[perf.rate >= perf.rate.max()-.001]
    return shortlist.sort_values(['wins','rate'], ascending=False).index[0]


def run(path, out):
    out.mkdir(parents=True, exist_ok=False)
    b = extension(path)
    x, close = design(b), b.close.to_numpy()
    original = d1.features(b).to_numpy()
    pieces, results = [], []
    for begin, start, stop in folds(365, 730):
        idx = positions(start, stop)
        choices = candidates(x, close, begin, start)
        base = d1_directions(original, close, idx, begin, start)
        data = frame(b, idx, base)
        data['fade'] = -data.trend
        data['always_up'], data['always_down'] = 1, -1
        keys = ['d1','trend','fade','always_up','always_down',*choices]
        for name, w in choices.items():
            score = x.to_numpy()[idx] @ w
            cuts = cutoffs(x.to_numpy()[start-30*D:start] @ w)
            data[name] = sides(score).ravel()
            data[name+'_strong'] = (abs(score) >= cuts).ravel()
        pieces.append(data)
        results += scores(data, keys, start//D)
        print('done', start//D, stop//D, flush=True)
    all_data = pd.concat(pieces,ignore_index=True)
    results += scores(all_data, keys, 'all')
    table = pd.DataFrame(results)
    table.to_csv(out/'development.csv', index=False, float_format='%.8f')
    summary = table.loc[table.fold=='all'].groupby('name')
    print(summary[['rate','up','down','predicted_up','selected_rate','selected_d1']].mean()
          .sort_values('rate',ascending=False).to_string())
    print('selected', select(table))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('extension',type=Path)
    p.add_argument('output',type=Path)
    args = p.parse_args()
    run(args.extension,args.output)
