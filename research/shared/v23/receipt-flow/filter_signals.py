"""RF01. Assign the next quarter without loading its settlement outcomes."""
from pathlib import Path
import sys
from market import START, M, CUTS, dump, minutes, quotes, require, np, pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler


def inputs(p, s, t, side, strength):
    i = (t-START)//M
    # Only the 60 preceding minutes and the FIRST completed minute at T.
    a, b = p[i-61:i+1], s[i-61:i+1]
    require(len(a) == len(b) == 62 and (a[1:,4]>0).all() and (b[1:,4]>0).all(), 'inputs')
    def ret(x, j, k):
        return side * (x[k,3]/x[j,3]-1) * 10000
    def signed(x):
        return side * (2*x[:,5].sum()/x[:,4].sum()-1)
    r = (a[1:61,3]/a[:60,3]-1)*10000
    z = [strength, np.sqrt(np.sum(r*r)), ret(a,55,60), ret(a,0,60), ret(a,60,61)]
    for j,k in [(55,60), (60,61)]:
        z.extend([signed(b[j+1:k+1]), signed(a[j+1:k+1]), ret(a,j,k)-ret(b,j,k)])
    require(np.isfinite(z).all(), 'non-finite input')
    return z


def past_label(train, cutoff, prices):
    i = (train.t.to_numpy()-CUTS[0])//M
    require((train.t+37*M < cutoff).all(), 'label crosses training period')
    def correct(lag):
        x, y = prices[i+lag], prices[i+lag+30]
        return (x>0) & (y>0) & ((y-x)*train.side.to_numpy()>0)
    return (correct(3) & correct(6)).astype(int)


def fit(x, y):
    scale = StandardScaler().fit(x)
    m = LogisticRegression(C=.1, max_iter=1000, tol=1e-10, solver='lbfgs')
    m.fit(scale.transform(x), y)
    require(m.n_iter_.max()<1000, 'convergence')
    # Export a single affine rule in original units, not a probability.
    weights = m.coef_[0]/scale.scale_
    return weights, float(m.intercept_[0] - scale.mean_ @ weights)


def select(q, x, prices):
    q = q.copy()
    saved = []
    for name in 'FPS':
        q[name] = 0
        q['score_'+name] = np.nan
    for block in range(4,12):
        for sign in (-1,1):
            ok = q.ready.eq(1) & q.side.eq(sign)
            train = q.index[ok & q.block.between(block-4,block-2)]
            cal = q.index[ok & q.block.eq(block-1)]
            now = q.index[ok & q.block.eq(block)]
            require(len(train)>100 and len(cal)>30 and len(now)>0, 'side support')
            y = past_label(q.loc[train], CUTS[block-1], prices)
            require(q.t.loc[cal].max()+M < CUTS[block], 'calibration cutoff')
            for name, size in [('F',11), ('P',5), ('S',1)]:
                w, bias = (np.ones(1), 0.) if name=='S' else fit(x[train,:size], y)
                cut = np.quantile(x[cal,:size] @ w + bias, .7)
                score = x[now,:size] @ w + bias
                q.loc[now,name] = (score>=cut).astype(int)
                q.loc[now,'score_'+name] = score
                saved.append(dict(block=block, side=sign, group=name,
                    n_fit=len(train), last_label_by=int(q.t.loc[train].max()+37*M),
                    n_cal=len(cal), last_input_by=int(q.t.loc[cal].max()+M),
                    first_test=int(q.t.loc[now].min()), bias=bias, cut=cut,
                    **{f'w{j}':a for j,a in enumerate(w)}))
    q = q[q.block>=4].copy()
    q['reason_F'] = np.select([q.ready.eq(0), q.F.eq(0)], ['missing','below'], default='kept')
    return q, pd.DataFrame(saved)


def run(folder, arc, out):
    p, s = [minutes(folder,k) for k in ['perp','spot']]
    q = pd.read_csv(out/'candidates.csv', float_precision='round_trip')
    x = np.array([inputs(p,s,r.t,r.side,r.strength) if r.ready else [np.nan]*11
                  for r in q.itertuples()])
    prices = quotes(arc,p)[0]
    decisions, estimates = select(q,x,prices)
    dump(estimates,out,'coefficients')
    dump(decisions,out,'decisions')


if __name__ == '__main__':
    run(*map(Path,sys.argv[1:]))
