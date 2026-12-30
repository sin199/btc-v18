"""LC01: train on mature labels, select at T without any post-close inputs."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
RF = HERE.parent/'receipt-flow'
sys.path.insert(0, str(RF))
from market import START, M, CUTS, require, minutes, quotes, dump, np, pd
from sklearn.ensemble import HistGradientBoostingClassifier

BASE = (CUTS[0]-START)//M
COLS = ['t', 'block', 'side', 'strength', 'd1', 'fade']


def read_candidates():
    q = pd.read_csv(RF/'results/candidates.csv', usecols=COLS, float_precision='round_trip')
    require(len(q)==5744 and (q.t.diff().iloc[1:]>=60*M).all(), 'candidate archive')
    require(q.side.isin([-1,1]).all() and (q.strength>=1).all(), 'invalid call')
    return q[COLS].copy()


def features(p, times):
    # p[at] begins at the decision instant and must never enter x.
    at = (times-START)//M
    require(at.min()>=241 and at.max()<=len(p), 'lookback')
    c = p[:,3]
    t = pd.to_datetime(times, unit='ms', utc=True)
    ny = t.tz_convert('America/New_York')
    day = t.hour*60 + t.minute
    local = ny.hour*60 + ny.minute
    result = []
    for start in range(0,len(at),4096):
        i = at[start:start+4096]
        j = i[:,None] - np.arange(241,0,-1)
        a = p[j]
        ok = (a[:,:,4]>0).all(axis=1)
        cols, width = [], {}
        for n in (5,15,60,240):
            h = a[:,-n:]
            ret = c[i-1]/c[i-n-1]-1
            width[n] = (h[:,:,1].max(axis=1)-h[:,:,2].min(axis=1))/c[i-1]*10000
            minute = h[:,:,3]/a[:,-n-1:-1,3]-1
            vol = np.sqrt(np.sum(minute**2,axis=1))*10000
            flow = 2*h[:,:,5].sum(axis=1)/np.maximum(1,h[:,:,4].sum(axis=1))-1
            cols.extend((ret*10000,width[n],vol,flow,h[:,:,6].sum(axis=1)))
        cols.extend([width[5]/np.maximum(width[60],1),width[15]/np.maximum(width[240],1)])
        x = np.column_stack(cols)
        x[~ok] = np.nan
        result.append(x)
    clock = np.column_stack([day,local,ny.weekday<5,day%60,day%480])
    return np.round(np.column_stack([np.vstack(result),clock]),6)


def strict_side(p, market, times, lag):
    price, delay, bad = market
    a = (times-CUTS[0])//M
    require(a.min()>=0 and (a+lag+30).max()<len(price), 'target outside tape')
    i = a+lag
    x, y = price[i], price[i+30]
    ok = (x>0)&(y>0)&(a>0)&~bad[np.maximum(a-1,0)]
    origin = p[BASE+a-1,3]
    for k in range(lag):
        bars = p[BASE+a+k]
        ok &= ~bad[a+k] & ((bars[:,1]-origin)*500<origin) & ((origin-bars[:,2])*500<origin)
    first = np.full(len(i),-1)
    side = np.zeros(len(i),int)
    for k in range(30):
        bars = p[BASE+i+k]
        ok &= ~bad[i+k]
        up, down = (bars[:,1]-x)*500>=x, (x-bars[:,2])*500>=x
        take = (first<0)&(up|down)
        first[take] = k
        side[take] = up[take].astype(int)-down[take].astype(int)
    ok &= (first>5) | ((first==5)&(delay[i+5]>=delay[i]))
    ok &= (side*(y-x)>0)
    return np.where(ok,side,0)


def fit_model(x,y):
    m = HistGradientBoostingClassifier(max_iter=50, learning_rate=.07, max_leaf_nodes=7,
        min_samples_leaf=512, l2_regularization=2, max_bins=63, early_stopping=False,
        random_state=2303)
    return m.fit(x,y)


def learn(p, market, q):
    # Only the first ten quarters can enter training. Last two never enter y.
    grid = np.arange(CUTS[0],CUTS[10]-60*M,5*M)
    z = features(p,grid)
    valid = np.isfinite(z).all(axis=1)
    early = strict_side(p,market,grid,2)
    late = strict_side(p,market,grid,5)
    target = np.where(early==late,early,0)
    hist = features(p,q.t.to_numpy())
    require(np.isfinite(hist).all(), 'incomplete candidate lookback')
    saved = []
    for name in 'LVS':
        q[name] = 0
        q['score_'+name] = np.nan
    for b in range(4,12):
        print('block',b,flush=True)
        use = valid & (grid>=CUTS[b-4]) & (grid<CUTS[b-1]-60*M)
        require(grid[use][-1]+36*M<CUTS[b-1], 'unmatured target')
        for sign in (-1,1):
            cal = q.index[(q.block==b-1)&(q.side==sign)]
            test = q.index[(q.block==b)&(q.side==sign)]
            require(q.t.loc[cal].max()<CUTS[b]<=q.t.loc[test].min(), 'bad split')
            for name, size in [('L',27),('V',22),('S',1)]:
                if name=='S':
                    reference = q.strength.loc[cal].to_numpy()
                    scores = q.strength.loc[test].to_numpy()
                    n = pos = 0
                else:
                    y = (target[use]==sign).astype(int)
                    n,pos = len(y),int(y.sum())
                    m = fit_model(z[use,:size],y)
                    reference = m.predict_proba(hist[cal,:size])[:,1]
                    scores = m.predict_proba(hist[test,:size])[:,1]
                cut = np.quantile(reference,.85)
                q.loc[test,'score_'+name] = scores
                q.loc[test,name] = (scores>=cut).astype(int)
                saved.append(dict(block=b,side=sign,model=name,n_train=n,positives=pos,
                   n_cal=len(cal),threshold=cut,first_train=grid[use][0] if n else 0,
                   last_train=grid[use][-1] if n else 0,last_cal=q.t.loc[cal].max(),
                   first_test=q.t.loc[test].min()))
    calls = q[q.block>=4].copy()
    require(len(calls)==4042 and not calls.isna().any().any(), 'lost calls')
    return calls,pd.DataFrame(saved)


def run(folder,arc,out):
    p = minutes(folder,'perp')
    calls, ledger = learn(p,quotes(arc,p),read_candidates())
    out.mkdir(exist_ok=False)
    dump(calls,out,'calls')
    dump(ledger,out,'fit')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
