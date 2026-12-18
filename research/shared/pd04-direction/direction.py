"""Fixed-time PD-04 forecasts and isolated offline settlement."""
import argparse
from pathlib import Path
import os
import sys
import subprocess
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
HERE = Path(__file__).resolve().parent
PARENT = HERE.parent/'pd03-clock'
sys.path.insert(0,str(PARENT))
from clock03 import tapes, np, pd, LO, N, D, universe, match, metrics, settle

RULES = ['original','ridge','reverse','long','short']


def bank(b):
    high,low,c,v = (pd.Series(b[:,n]) for n in [2,3,4,5])
    sq = np.log(c/c.shift())**2
    features = {}
    for n in (3,12,48,288):
        top = high.rolling(n).max()
        bottom = low.rolling(n).min()
        extent = (top-bottom).replace(0,np.nan)
        center = (((high+low+c)*v/3).rolling(n).sum()/v.rolling(n).sum())
        rms = sq.rolling(n).sum().pow(.5).replace(0,np.nan)
        features[f'return{n}'] = np.log(c/c.shift(n))/rms
        features[f'position{n}'] = (2*c-bottom-top)/extent
        features[f'offset{n}'] = (c-center)/extent
    return pd.DataFrame(features).fillna(0), (v.rolling(289).min()>0).to_numpy()


def predict(b,original):
    features,valid = bank(b)
    X = features.to_numpy()
    models,rows = [],[]
    for d in range(95,365,30):
        left = d*D
        train = np.arange(left-90*D,left-12)
        tr = train[valid[train]&(b[train+2,5]>0)&(b[train+12,5]>0)]
        assert tr.max()+12<left and len(tr)>0
        y = np.sign(b[tr+12,4]-b[tr+2,1])
        scale = np.sqrt(np.mean(X[tr]**2,axis=0))
        scale[scale==0] = 1
        z = np.clip(X[tr]/scale,-5,5)
        beta = np.linalg.solve(z.T@z+.1*len(tr)*np.eye(z.shape[1]),z.T@y)
        models.append(dict(fold=d,n=len(tr),train_first=tr.min(),last_outcome=tr.max()+12,
            test_first=left,**dict(zip(features.columns,beta)),
            **{'scale_'+k:s for k,s in zip(features.columns,scale)}))
        for row in original[(original.i>=left)&(original.i<left+30*D)].itertuples():
            i,old = row.i,row.side
            assert i+12<N and old==np.sign(b[i,4]-b[i-12,4]) and old in (-1,1)
            assert int(b[i,0])+300000==row.decision_ms
            score = float(np.clip(X[i]/scale,-5,5)@beta) if valid[i] else 0.
            new = int(np.sign(score)) or old
            rows.append(dict(i=i,fold=d,decision_ms=row.decision_ms,score=score,
                             fallback=score==0,original=old,ridge=new,reverse=-old,long=1,short=-1))
    result = pd.DataFrame(rows)
    np.testing.assert_array_equal(result.i,original.i)
    return result,pd.DataFrame(models)


def touch(b,i):
    bars = b[i+2:i+13]
    if (bars[:,5]<=0).any():
        return 'missing'
    x = bars[0,1]
    for r in bars:
        up,dn = r[2]/x>=1.002-1e-12,r[3]/x<=.998+1e-12
        if up and dn:
            return 'both'
        if up or dn:
            return 'up' if up else 'down'
    return 'neither'


def summary(g):
    n = len(g)
    valid = g[g.valid]
    realized = valid.actual
    a = valid.correct
    recalls = [a[realized==s].mean() for s in (1,-1)]
    path = valid.path
    return dict(n=n,invalid=n-len(valid),hits=a.sum(),accuracy=a.mean(),balanced=np.mean(recalls),
                gross=valid.bp0.mean(),net=valid.bp7.mean(),stress=valid.bp15.mean(),
                first_right=(path=='right').sum(),first_wrong=(path=='wrong').sum(),
                both=(path=='both').sum(),neither=(path=='neither').sum(),missing=(path=='missing').sum(),
                recovered=((path=='wrong')&(a==1)).sum())


def evaluate(b,signals,rule,pool):
    sent = dict(zip(signals.i,signals[rule]))
    cash = settle(b,sent)
    cash['actual'] = np.sign(b[cash.i+12,4]-b[cash.i+1+cash.delay_min//5,1])
    cash['path'] = 'not_tested'
    for j in cash.index[cash.delay_min==5]:
        s = cash.at[j,'side']
        t = touch(b,cash.at[j,'i'])
        cash.at[j,'path'] = ('right' if s=={'up':1,'down':-1}[t] else 'wrong') if t in ('up','down') else t
    events = match(pool,sent,True)
    events['i'] = pd.to_numeric(events.i)
    return cash,events


def paired(g):
    z = g.pivot(index='i',columns='rule',values='correct')
    assert z.notna().all().all()
    days = z.index.to_numpy()//D-95
    raw = np.random.default_rng(191204).integers(0,270,(10000,39))
    ix = ((raw[:,:,None]+np.arange(7))%270).reshape(10000,-1)[:,:270]
    n = np.bincount(days,minlength=270)[ix].sum(1)
    simple_best = z[['reverse','long','short']].mean().max()
    for label,y in [('chance',z.ridge-.5),('original',z.ridge-z.original)]:
        sums = np.bincount(days,weights=y,minlength=270)[ix].sum(1)
        sims = sums[n>0]/n[n>0]
        lo,hi = np.quantile(sims,[.003125,.996875])
        yield dict(control=label,n=len(z),delta=y.mean(),lo=lo,hi=hi,valid=len(sims),
            best_other=simple_best,passed=len(sims)>=9900 and lo>0 and z.ridge.mean()>simple_best)


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError('Use assertions and a new directory')
    for root,file in [(HERE,'INPUTS.sha256'),(PARENT,'SHA256SUMS'),(PARENT,'BUDGET.sha256')]:
        subprocess.run(['sha256sum','--quiet','-c',file],cwd=root,check=True)
    orig = pd.read_csv(PARENT/'capped/calls.csv',float_precision='round_trip')
    out = {k:[] for k in ('models','signals','ledger','events','costs','alerts','paired','changes')}
    for k,start,b in tapes():
        meta = dict(venue=k,start=start)
        base = orig[(orig.venue==k)&(orig.start==start)]
        pred,trained = predict(b,base)
        out['models'].append(trained.assign(**meta))
        pool = universe(b,LO,N)
        early_sets,ledger = {},[]
        for rule in RULES:
            tags = dict(**meta,rule=rule)
            cash,events = evaluate(b,pred,rule,pool)
            if rule=='original':
                np.testing.assert_allclose(cash[cash.delay_min==5].bp7,base.bp7,rtol=0,atol=1e-9)
            out['events'].append(events.assign(**tags))
            early_sets[rule] = set(events.loc[events.lead_s>=615,'e'])
            for seconds in [0,15,89,90]:
                r = metrics(events,len(pred),seconds)
                out['alerts'].append(dict(**tags,shared15=len(early_sets[rule]&early_sets['original']),**r))
            ledger.append(cash.assign(**tags))
            for lag,g in cash.groupby('delay_min'):
                for s in [0,1,-1]:
                    p = g if s==0 else g[g.side==s]
                    if len(p):
                        out['costs'].append(dict(**tags,delay_min=lag,side=s,**summary(p)))
        table = pd.concat(ledger,ignore_index=True)
        out['ledger'].append(table)
        main_cash = table[table.delay_min==5]
        out['paired'].extend(dict(**meta,**row) for row in paired(main_cash))
        actual = main_cash[main_cash.rule=='original'].actual.to_numpy()
        pred['actual'] = actual
        pred['changed'] = pred.original!=pred.ridge
        pred['fixed'] = pred.changed&(pred.ridge==actual)
        pred['spoiled'] = pred.changed&(pred.original==actual)
        pred['beijing'] = pd.to_datetime(pred.decision_ms,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai').dt.strftime('%Y-%m-%d %H:%M')
        out['signals'].append(pred.assign(**meta))
        for s in [0,1,-1]:
            g = pred if s==0 else pred[pred.ridge==s]
            out['changes'].append(dict(**meta,new_side=s,n=len(g),fallback=g.fallback.sum(),
                changed=g.changed.sum(),fixed=g.fixed.sum(),spoiled=g.spoiled.sum(),
                unchanged_right=((~g.changed)&(g.ridge==g.actual)).sum()))
    dest.mkdir(parents=True)
    for name,rows in out.items():
        df = pd.concat(rows,ignore_index=True) if isinstance(rows[0],pd.DataFrame) else pd.DataFrame(rows)
        df.to_csv(dest/(name+'.csv'),index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    main(p.parse_args().dest)
