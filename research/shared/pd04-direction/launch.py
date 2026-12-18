"""PD-04C: forecast the first close 50 bp away from delayed entry."""
from pathlib import Path
import argparse
import subprocess
from direction import bank, tapes, evaluate, metrics, HERE, D, N, LO, universe, np, pd


def targets(b):
    i = np.arange(N-12)
    move = b[i[:,None]+np.arange(2,13),4]/b[i+2,None,1]-1
    valid = b[i[:,None]+np.arange(2,13),5].min(1)>0
    sides = np.where(abs(move)>=.005-1e-12,np.sign(move),0)
    first = np.argmax(sides!=0,axis=1)
    return np.where(valid,sides[i,first],np.nan)


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError('Use assertions and a new output directory')
    subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS'],cwd=HERE,check=True)
    data = pd.read_csv(HERE/'results/signals.csv')
    ledger,summary,tests = [],[],[]
    for venue,start,b in tapes():
        meta = dict(venue=venue,start=start)
        g = data[(data.venue==venue)&(data.start==start)].copy()
        x,ok = bank(b)
        x = x.to_numpy()
        y = targets(b)
        for d,part in g.groupby('fold'):
            j = np.arange((d-90)*D,d*D-12)
            tr = j[ok[j]&np.isfinite(y[j])]
            assert tr.max()+12<d*D
            scale = np.sqrt((x[tr]**2).mean(0))
            scale[scale==0] = 1
            z = np.clip(x[tr]/scale,-5,5)
            beta = np.linalg.solve(z.T@z+.1*len(z)*np.eye(12),z.T@y[tr])
            q = part.i.to_numpy()
            g.loc[part.index,'launch_score'] = np.where(ok[q],np.clip(x[q]/scale,-5,5)@beta,0.)
        assert g.launch_score.notna().all()
        g['launch'] = np.where(g.launch_score==0,g.original,np.sign(g.launch_score)).astype(int)
        g['target'] = y[g.i]
        assert g.target.notna().all()
        pool = universe(b,LO,N)
        for label in ['original','reverse','ridge','launch']:
            cash,m = evaluate(b,g,label,pool)
            a = cash[cash.delay_min==5]
            g[label+'_good'] = (g[label]==g.target).astype(int)
            right = g[label+'_good'].sum()
            n = (g.target!=0).sum()
            summary.append(dict(**meta,rule=label,issued=len(g),right=right,wrong=n-right,
                quiet=len(g)-n,share=right/len(g),conditional=right/n,
                up_right=((g.target==1)&(g[label]==1)).sum(),down_right=((g.target==-1)&(g[label]==-1)).sum(),
                expiry=a.correct.mean(),net=a.bp7.mean(),early=metrics(m,len(g),15)['early']))
        ledger.append(g)
        rng = np.random.default_rng(191206)
        raw = rng.integers(0,270,(10000,39))
        ix = ((raw[:,:,None]+np.arange(7))%270).reshape(10000,-1)[:,:270]
        days = g.i.to_numpy()//D-95
        count = np.bincount(days,minlength=270)[ix].sum(1)
        for label in ['original','reverse','ridge']:
            v = g.launch_good-g[label+'_good']
            total = np.bincount(days,weights=v,minlength=270)[ix].sum(1)
            sims = total[count>0]/count[count>0]
            lo,hi = np.quantile(sims,[.05/24,1-.05/24])
            tests.append(dict(**meta,control=label,delta=v.mean(),lo=lo,hi=hi,valid=len(sims),
                              passed=lo>0 and len(sims)>=9900))
    dest.mkdir(parents=True)
    pd.concat(ledger).to_csv(dest/'ledger.csv',index=False)
    pd.DataFrame(summary).to_csv(dest/'summary.csv',index=False)
    pd.DataFrame(tests).to_csv(dest/'tests.csv',index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    main(p.parse_args().dest)
