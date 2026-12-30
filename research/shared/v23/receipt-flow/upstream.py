"""Replay the 30m G2 and C1 labels on contiguous Binance segments only."""
from pathlib import Path
import sys
from market import START, CUTS, M, DAY, require, minutes, dump, np, pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'confidence'))
import c1_model as c1
from core import features, probability
from train import fit_head

D = 288


def five(p):
    a = p.reshape(-1, 5, 7)
    bars = pd.DataFrame(dict(t=START + (np.arange(len(a))+1)*5*M,
        open=a[:,0,0]/100, high=a[:,:,1].max(axis=1)/100,
        low=a[:,:,2].min(axis=1)/100, close=a[:,-1,3]/100,
        volume=a[:,:,4].sum(axis=1)/1000))
    return bars, (a[:,:,4] > 0).all(axis=1)


def matrices(b, valid):
    # Never impute a gap. Re-warm all indicators on each uninterrupted segment.
    bounds = np.flatnonzero(np.diff(np.r_[0,valid,0]))
    blocks, positions = [], []
    for i,j in bounds.reshape(-1,2):
        if j-i <= D:
            continue
        z = b.iloc[i:j].reset_index(drop=True)
        positions.append(np.arange(i+D,j))
        blocks.append([np.asarray(f(z))[D:] for f in
                       (features, c1.d6.features, c1.l1.features, c1.features)])
    idx = np.concatenate(positions)
    x = [np.vstack(col) for col in zip(*blocks)]
    require(all(np.isfinite(a).all() for a in x), 'features')
    return idx, x


def ridge(x, y, penalty, floor=None):
    rms = np.mean(x*x, axis=0)**.5
    rms = np.where(rms == 0, 1, rms) if floor is None else np.maximum(rms, floor)
    z = x/rms
    g = z.T @ z / len(z) + penalty*np.eye(z.shape[1])
    return np.round(np.linalg.solve(g, z.T @ y/len(z))/rms, 12)


def learn(b, valid, cutoff):
    require(b.t.iat[-1] <= cutoff-60*M, 'upstream embargo')
    idx, (x, a, l, h) = matrices(b, valid)
    c = b.close.to_numpy()
    gaps = np.r_[0, np.cumsum(~valid)]
    def complete(n):
        v = np.flatnonzero(idx+n < len(c))
        return v[gaps[idx[v]+n+1] == gaps[idx[v]+1]]
    i = complete(6)
    y = np.sign(c[idx[i]+6]-c[idx[i]])
    i, y = i[y != 0], y[y != 0]
    heads = [fit_head(k, x[i], (y>0).astype(int), x[i][::137]) for k in c1.d1.FAMILIES]
    da, dl = [ridge(mat[i], y, c1.d6.RIDGE) for mat in (a,l)]
    j = complete(12)
    r = idx[j]
    sides = np.column_stack([np.sign(c[r+n]-c[r]) for n in (6,9,12)])
    w = ridge(h[j], .5*sides[:,0]+.5*sides.mean(axis=1), 1., 1e-8)
    tail = b.t.values[idx] > b.t.iat[-1]-30*DAY
    cut = np.quantile(abs(h[tail] @ w), .90)
    require(cut > 0 and tail.sum() > 25*D, 'C1 cutoff')
    info = dict(train_first=b.t.iat[0], train_end=b.t.iat[-1], d1_rows=len(i),
                response_rows=len(j), calibration_rows=tail.sum(), p90=cut)
    return (heads, da, dl, w, cut), info


def label(b, valid, model):
    heads, da, dl, w, cut = model
    j, (x, a, l, h) = matrices(b, valid)
    base = np.where(sum(probability(k,x)[:,1] for k in heads)>1,1,-1)
    new, local = [c1.d6._scores(z, coef[None,:])[:,0] for z,coef in ((a,da),(l,dl))]
    def aligned(v):
        padded = np.zeros((len(b),1))
        padded[j,0] = v
        return padded
    g = c1.g2(b, aligned(base), aligned(new), aligned(local))[j,0]
    c = b.close.to_numpy()
    score = h @ w
    return pd.DataFrame(dict(t=b.t.values[j], d1=base, side=g,
        fade=-np.sign(c[j]-c[j-12]).astype(int), score=score, strength=abs(score)/cut,
        selected=(g*score >= cut)))


def run(folder, out):
    out.mkdir(exist_ok=False)
    p = minutes(folder, 'perp')
    bars, valid = five(p)
    results, info, last = [], [], 0
    def window(start, end):
        # [start, end) close times
        i,j = [(t-START)//(5*M)-1 for t in (start,end)]
        return bars.iloc[i:j].reset_index(drop=True), valid[i:j]
    for k,(start,end) in enumerate(zip(CUTS,CUTS[1:])):
        print('quarter', k, flush=True)
        lower = int((pd.Timestamp(start,unit='ms',tz='UTC') - pd.DateOffset(years=1)).timestamp())*1000
        model, detail = learn(*window(lower+5*M, start-55*M), start)
        q = label(*window(start-D*5*M, end-60*M), model)
        require(q.t.min() >= start and q.t.max() < end-60*M, 'block')
        raw = q[q.selected].drop(columns='selected').copy()
        use = []
        for t in raw.t:
            if t >= last + 60*M:
                last = t
                use.append(True)
            else:
                use.append(False)
        raw = raw.loc[use].copy()
        raw['block'] = k
        raw['ready'] = 1
        results.append(raw)
        info.append(dict(block=k, start=start, end=end, **detail, grid=(end-start)//(5*M),
                         usable=len(q), g2=(q.side!=0).sum(), c1=q.selected.sum(), spaced=len(raw)))
    cand = pd.concat(results, ignore_index=True)
    spot = minutes(folder, 'spot')
    for k,t in enumerate(cand.t):
        i = (t-START)//M
        if not all((z[i-60:i+1,4] > 0).all() for z in (p,spot)):
            cand.loc[k,'ready'] = 0
    require((np.diff(cand.t) >= 60*M).all(), 'spacing')
    dump(pd.DataFrame(info), out, 'folds')
    dump(cand, out, 'candidates')


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
