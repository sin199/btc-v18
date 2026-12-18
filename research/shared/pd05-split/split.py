"""PD-05 separate causal logistic fits. Test inputs never include a future event."""
import argparse
from pathlib import Path
import subprocess
import sys
HERE = Path(__file__).resolve().parent
PD4 = HERE.parent/'pd04-direction'
sys.path.insert(0,str(PD4))
from direction import bank, tapes, np, pd, LO, N, D, universe
from scipy.optimize import minimize
from scipy.special import expit

SIGNS = [('up',1),('down',-1)]


def anchors(c,side):
    n = len(c)
    shock = np.r_[np.zeros(12,bool),side*(c[12:]/c[:-12]-1)>=.01-1e-12]
    possible = np.zeros(n,int)
    # a = hypothetical endpoint minus twelve. Test the known prefix a..i only.
    blocked = np.zeros(n,bool)
    for distance in range(10):
        a = np.arange(n-distance)
        i = a+distance
        blocked[a] |= shock[i] | (side*(c[i]/c[a]-1)>=.0025-1e-12)
        possible[i] += ~blocked[a]
    return possible


def matrix(b):
    f,ok = bank(b)
    for name,s in SIGNS:
        f[name] = anchors(b[:,4],s)
    sq = pd.Series(np.r_[np.nan,np.diff(np.log(b[:,4]))**2])
    v = pd.Series(b[:,5])
    for n in (12,D):
        f['rv'+str(n)] = np.sqrt(sq.rolling(n).sum())
    f['vol_ratio'] = v.rolling(12).mean()/v.rolling(D).mean()
    return f,ok&np.isfinite(f.to_numpy()).all(1)


def targets(b,lo,hi,ok):
    weights = np.zeros((hi-lo,2))
    events = [0,0]
    for e,s,f,slots in universe(b,0,hi):
        if e<lo or e>=hi:
            continue
        good = [j for j in slots if j>=lo and ok[j] and j+12<hi and f-j>=3]
        if good:
            col = int(s<0)
            weights[np.array(good)-lo,col] += 1/len(good)
            events[col] += 1
    np.testing.assert_allclose(weights.sum(0),events)
    return weights,events


def fit(x,p):
    yes = p>0
    assert yes.any() and not yes.all()
    w = np.where(yes,.5*p/p.sum(),.5/(~yes).sum())
    def loss(theta):
        logits = x@theta
        err = w*(expit(logits)-yes)
        grad = x.T@err
        grad[1:] += .1*theta[1:]
        return (w@(np.logaddexp(0,logits)-yes*logits)+.05*(theta[1:]@theta[1:]),grad)
    sol = minimize(loss,np.zeros(x.shape[1]),jac=True,method='L-BFGS-B',
                   options={'ftol':1e-15,'gtol':1e-10,'maxiter':300})
    assert sol.success and np.max(abs(sol.jac))<1e-7
    return sol.x


def predict(b):
    features,ok = matrix(b)
    X = features.to_numpy()
    rows,models = [],[]
    for fold in range(95,365,30):
        left,hi = (fold-90)*D,fold*D
        w,counts = targets(b[:hi],left,hi,ok[:hi])
        tr = np.flatnonzero(ok[left:hi-12])+left
        te = np.arange(hi,min(hi+30*D,N-12))
        assert tr[-1]+12<te[0] and te[-1]+12<N
        mu,sd = X[tr].mean(0),X[tr].std(0)
        sd[sd==0] = 1
        def design(j):
            return np.column_stack([np.ones(len(j)),np.clip((X[j]-mu)/sd,-5,5)])
        x = design(tr)
        frame = pd.DataFrame(dict(i=te,fold=fold,ready=ok[te],
                                  up=features.up.to_numpy()[te],down=features.down.to_numpy()[te]))
        for col,(name,side) in enumerate(SIGNS):
            p = w[tr-left,col]
            assert (features[name].to_numpy()[tr[p>0]]>0).all()
            beta = fit(x,p)
            frame[name+'_logit'] = np.where(ok[te],design(te)@beta,np.nan)
            models.append(dict(fold=fold,side=side,n=len(tr),first=tr[0],last_end=tr[-1]+12,
                test_first=te[0],positive_rows=(p>0).sum(),positive_events=counts[col],
                intercept=beta[0],**{'b_'+k:v for k,v in zip(features,beta[1:])},
                **{'mu_'+k:v for k,v in zip(features,mu)},**{'sd_'+k:v for k,v in zip(features,sd)}))
        rows.append(frame)
    grid = pd.concat(rows,ignore_index=True)
    i = grid.i.to_numpy()
    grid['original'] = np.sign(b[i,4]-b[i-12,4]).astype(int)
    grid['reverse'] = -grid.original
    grid['count'] = np.where(grid.up==grid.down,grid.reverse,np.sign(grid.up-grid.down)).astype(int)
    u = grid.up_logit.where(grid.up>0,-np.inf)
    d = grid.down_logit.where(grid.down>0,-np.inf)
    grid['split'] = np.where(u>d,1,np.where(d>u,-1,grid['count']))
    raw = grid.up_logit-grid.down_logit
    clear = (raw.abs()>=np.log(2))&(((raw>0)&(u>0))|((raw<0)&(d>0)))
    grid['selective'] = np.where(clear,grid.split,0)
    grid.loc[~grid.ready,['split','selective']] = 0
    grid['decision_ms'] = b[i,0].astype('int64')+300000
    return grid,pd.DataFrame(models)


def check():
    for root,name in [(HERE,'INPUTS.sha256'),(PD4,'SHA256SUMS'),(PD4.parent/'pd03-clock','INPUTS.sha256')]:
        subprocess.run(['sha256sum','--quiet','-c',name],cwd=root,check=True)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    out = p.parse_args().dest
    if not __debug__ or out.exists():
        raise RuntimeError('Use assertions and a new destination')
    check()
    grids,models = [],[]
    for venue,start,b in tapes():
        g,m = predict(b)
        grids.append(g.assign(venue=venue,start=start))
        models.append(m.assign(venue=venue,start=start))
    out.mkdir(parents=True)
    pd.concat(models).to_csv(out/'models.csv',index=False)
    pd.concat(grids).to_csv(out/'scores.csv.gz',index=False,compression=dict(method='gzip',mtime=0))
