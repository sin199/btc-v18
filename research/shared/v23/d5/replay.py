"""Paired chronological replay, using original D1 weights only after their cutoff."""
import argparse
from pathlib import Path
from d5_model import D, HORIZONS, HERE, d1, np, pd, design, sides
from comparisons import archive, extension, recent, folds, positions, d1_directions, frame
from fit import fit, load
from metrics import describe, summarize, gates


def replay(b, venue, model, first_day=None):
    close = b.close.to_numpy()
    x = design(b)
    if list(x) != model['features']:
        raise ValueError('wrong schema')
    original = d1.features(b).to_numpy()
    periods = [(0,D,len(b))] if first_day is None else folds(first_day, len(b)//D)
    parts = []
    for begin, start, stop in periods:
        ix = positions(start,stop)
        if first_day is None:
            if b.t.iloc[ix[0]] <= d1.CUTOFF:
                raise ValueError('cannot score a fitted window')
            weights, cuts = np.asarray(model['coef']).T, model['cuts']
            baseline = d1_directions(original,close,ix,venue=venue)
        else:
            training = b.iloc[begin:start].reset_index(drop=True)
            _, weights, cuts = fit(training,model['model'])
            baseline = d1_directions(original,close,ix,begin,start)
        score = x.to_numpy()[ix] @ weights
        part = frame(b,ix,baseline)
        part['d5'] = sides(score).ravel()
        part['score'] = score.ravel()
        part['cut'] = np.tile(cuts,len(ix))
        part['strong'] = (np.abs(score)>=cuts).ravel()
        part['fit_end'] = d1.CUTOFF if first_day is None else b.t.iloc[start-1]
        parts.append(part)
        print(venue, 'done', start//D, stop//D, len(ix), flush=True)
    return pd.concat(parts, ignore_index=True)


def run(venue, history, out, weights):
    out.mkdir(parents=True, exist_ok=False)
    model = load(venue, weights)
    b = archive(venue)
    first_day = 185
    if venue=='okx':
        older = extension(history)
        b = pd.concat([older.iloc[-365*D:],b], ignore_index=True)
        first_day = 365
    rows, segments = [], []
    long = replay(b,venue,model,first_day)
    new = replay(recent(venue),venue,model)
    for period, data, block in [('archive',long,7),('recent',new,2)]:
        data.to_csv(out/f'{period}.csv.gz',index=False, compression={'method':'gzip','mtime':0})
        rows.extend(dict(venue=venue,period=period,**r) for r in summarize(data,block))
        for (h,fit_end), g in data.groupby(['h','fit_end']):
            for name, keep in [('all',np.ones(len(g),bool)),('strong',g.strong)]:
                segments.append(dict(period=period, h=h, fit_end=fit_end, group=name,
                        from_t=g.t.min(), to_t=g.t.max(), **describe(g,keep)))
    summary = pd.DataFrame(rows)
    summary.to_csv(out/'summary.csv',index=False,float_format='%.9f')
    pd.DataFrame(segments).to_csv(out/'segments.csv',index=False,float_format='%.9f')
    d1.save(out/'gates.json', dict(venue=venue,horizons=HORIZONS,model=model['version'],
                                  decisions=gates(summary)))
    print(summary.loc[summary.group.isin(['all','strong']), [
        'period','h','group','n','d1','d5','fade','reference','rate','delta','delta_lo','delta_hi',
        'd5_up_recall','d5_down_recall']].to_string(index=False))
    print(gates(summary))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('venue',choices=['bn','okx'])
    p.add_argument('destination',type=Path)
    p.add_argument('--extension',type=Path)
    p.add_argument('--weights',type=Path,default=HERE/'weights')
    a = p.parse_args()
    if a.venue=='okx' and not a.extension:
        p.error('provide the verified OKX --extension')
    run(a.venue,a.extension,a.destination,a.weights)
