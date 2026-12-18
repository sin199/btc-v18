"""Frozen score-only and state calibration of W09 Clean, with event rematching."""
import hashlib
import json
from pathlib import Path
import sys
from collections import defaultdict

ROOT = Path(__file__).resolve().parent
W09 = ROOT.parent/'w09-diagnosis'
sys.path.insert(0, str(W09))
from grid import np, pd, D, F, T, PERIODS, read, market
from audit09 import net, universe
from scipy.special import expit, logit


def verify_inputs():
    # The W08 manifest grew after W09. Pin every original entry via the old digest.
    old = W09.parent/'w08-onset'
    for folder, name in [(W09,'INPUTS.sha256'), (ROOT,'INPUTS.sha256'), (old,'SHA256SUMS')]:
        for line in (folder/name).read_text().splitlines():
            expected, rel = line.split(maxsplit=1)
            buf = (folder/rel).read_bytes()
            if folder == W09 and rel == '../w08-onset/SHA256SUMS':
                additions = {'diagnose.py','diagnosis/events.csv','diagnosis/coverage.csv'}
                buf = ''.join(z for z in buf.decode().splitlines(keepends=True)
                              if z.split()[1].removeprefix('./') not in additions).encode()
            assert hashlib.sha256(buf).hexdigest() == expected, rel


def context(prices, side, score, cut):
    assert len(prices) == 289 and score >= cut > 0
    r = np.diff(np.log(prices))
    h = r[-12:]
    return np.array([np.log(score/cut), side*h.sum()/abs(h).sum(),
                     .5*np.log((h@h/len(h))/(r@r/len(r)))])


def features(records, data):
    return np.stack([context(data[i-D:i+1,4], side, score, cut)
                     for i,side,score,cut in records[['i','side','score','cut']].itertuples(index=False)])


def fit(train, raw):
    y = train.correct.to_numpy(float)
    mean, scale = raw.mean(0), raw.std(0)
    assert (scale > 0).all()
    z = np.clip((raw-mean)/scale, -4, 4)
    rate = {s:(float(a.correct.sum())+10)/(len(a)+20) for s,a in train.groupby('side')}
    base = logit(train.side.map(rate).to_numpy())
    params = {}
    for model, width in [('score',1),('state',3)]:
        x = z[:,:width]
        slope = np.zeros(width)
        for step in range(50):
            p = expit(base+x@slope)
            gradient = x.T@(p-y)+20*slope
            if np.linalg.norm(gradient)<1e-10:
                break
            hessian = (x.T*(p*(1-p)))@x+20*np.eye(width)
            slope -= np.linalg.solve(hessian, gradient)
        else:
            raise RuntimeError('ridge fit did not converge')
        params[model] = slope.tolist()
    return dict(mean=mean.tolist(), scale=scale.tolist(), base=rate, slopes=params)


def predict(model, x, sides):
    base = sides.map(model['base']).to_numpy()
    z = np.clip((x-model['mean'])/model['scale'], -4, 4)
    probs = dict(base=base)
    for method, beta in model['slopes'].items():
        probs[method] = expit(logit(base)+z[:,:len(beta)]@beta)
    return probs


def evaluate(k, test, probs, data, output):
    lo, hi = PERIODS['main']
    events = universe(data, lo, hi)
    days = (test.i.to_numpy()-lo)//D
    assert min(days)>=0 and max(days)<90
    rng = np.random.default_rng(141218)
    block = rng.integers(0,90,(10000,13,1))
    draws = ((block+np.arange(7))%90).reshape(10000,-1)[:,:90]
    def daily(v):
        return np.bincount(days,weights=v,minlength=90)[draws].sum(1)
    n = daily(np.ones(len(test)))
    y = test.correct.to_numpy(float)
    base_loss = (probs['base']-y)**2
    records = test[['venue','i','utc','side','score','cut','correct','entry','finish','net_bp']].copy()
    for method,p in probs.items():
        loss = (p-y)**2
        gain = base_loss-loss
        reps = daily(gain)[n>0]/n[n>0]
        low, high = np.quantile(reps,[.00625,.99375])
        output['brier'].append(dict(venue=k,model=method,calls=len(y),accuracy=y.mean(),mean_p=p.mean(),
            brier=loss.mean(),half=.25,gain=gain.mean(),low=low,high=high,valid=len(reps),
            passed=bool(low>0 and loss.mean()<.25)))
        records['p_'+method]=p
        keep = (p>probs['base']) if method!='base' else np.ones(len(y),bool)
        records['keep_'+method]=keep
        chosen = test[keep]
        sides = dict(zip(chosen.i, chosen.side))
        taken = {}
        for e,side,first,slots in events:
            j = next((i for i in slots if sides.get(i)==side and i not in taken),None)
            if j is not None:
                taken[j] = (e, (first-j)*300-15>=600)
        records['event_'+method]=pd.array([taken[i][0] if i in taken else None for i in test.i],dtype='Int64')
        records['early_'+method]=[taken.get(i,(None,False))[1] for i in test.i]
        if method=='base':
            assert set(taken)==set(test.i[test.hit])
            assert np.array_equal(records.early_base, test.early)
            assert all(taken[r.i][0]==r.e for r in test[test.hit].itertuples())
        for s in [0,1,-1]:
            sub = chosen[chosen.side==s] if s else chosen
            total = sum(not s or s==e[1] for e in events)
            hits = sum(i in taken for i in sub.i)
            early = sum(taken[i][1] for i in sub.i if i in taken)
            size = len(sub)
            common = dict(venue=k,model=method,side=s,sent=size)
            output['summary'].append(dict(**common,correct=int(sub.correct.sum()),accuracy=sub.correct.mean(),
                positive=sub.positive.mean(),net_bp=sub.net_bp.mean(),events=total,hits=hits,early=early,
                recall=hits/total,unmatched=size-hits,false_rate=1-hits/size if size else np.nan,
                missed=total-hits,miss_rate=1-hits/total))
            if size:
                ii = sub.i.to_numpy()
                for delay in (0,5,10):
                    entry = data[ii+1+delay//5,1]
                    for fee,slip in [(5,2),(10,5)]:
                        result = net(entry,sub.finish.to_numpy(),sub.side.to_numpy(),fee,slip)
                        if (delay,fee,slip)==(5,5,2):
                            np.testing.assert_allclose(result,sub.net_bp,atol=1e-7,rtol=0)
                        output['stress'].append(dict(**common,delay=delay,fee=fee,slip=slip,
                            accuracy=((sub.finish-entry)*sub.side>0).mean(),
                            net_bp=result.mean(),win_rate=(result>0).mean()))
    return records


def run(out):
    verify_inputs()
    out.mkdir(exist_ok=False,parents=True)
    all_calls = read(W09/'results/calls.csv.gz').query("policy=='Clean'")
    folds = read(W09/'results/folds.csv')
    tables = defaultdict(list)
    models, records = {}, []
    for k in ('bn','okx'):
        data = market(k)[0]
        calls = all_calls[all_calls.venue==k].sort_values('i').reset_index(drop=True)
        assert calls.i.is_unique
        for period,(lo,hi) in PERIODS.items():
            rows = calls[calls.period==period]
            assert ((rows.i>=lo)&(rows.i+12<hi)).all()
            assert (np.diff(rows.i)>=7).all()
            if period=='tail':
                assert rows.empty
                continue
            for f in folds[(folds.venue==k)&(folds.period==period)].itertuples():
                assert f.train_target < f.cal_start and f.cal_target < f.test_start and f.bank_last < f.test_start
                block=rows[rows.seg==f.seg]
                assert (block.i>=f.test_start).all()
                np.testing.assert_allclose(block.cut,f.cut19,rtol=0,atol=1e-11)
        i = calls.i.to_numpy()
        np.testing.assert_array_equal(data[i,0]+F,T+(i+1)*F)
        np.testing.assert_allclose(calls.close,data[i,4],rtol=0,atol=1e-8)
        np.testing.assert_allclose(calls.entry,data[i+2,1],rtol=0,atol=1e-8)
        np.testing.assert_allclose(calls.finish,data[i+12,4],rtol=0,atol=1e-8)
        np.testing.assert_array_equal(calls.correct,(calls.finish-calls.entry)*calls.side>0)
        np.testing.assert_array_equal(calls.positive,calls.net_bp>0)
        train,test = (calls[calls.period==p].copy() for p in ['prior','main'])
        assert train.i.max()+12<PERIODS['main'][0]<=test.i.min()
        model = fit(train,features(train,data[:PERIODS['main'][0]]))
        models[k]=model
        x = features(test,data)
        p = predict(model,x,test.side)
        # Verify truncation at every decision, without using any label column.
        for idx,r in enumerate(test.itertuples()):
            b = data[:r.i+1,4]
            np.testing.assert_array_equal(context(b[-289:],r.side,r.score,r.cut),x[idx])
        out_rows = evaluate(k,test,p,data,tables)
        out_rows[['score_log','efficiency','vol_rel']]=x
        records.append(out_rows)
        print(k, len(train),len(test),'tail 0')
    (out/'models.json').write_text(json.dumps(models,indent=2,sort_keys=True,allow_nan=False)+'\n')
    tables['forecasts']=pd.concat(records)
    for key,items in tables.items():
        pd.DataFrame(items).to_csv(out/(key+'.csv'),index=False,float_format='%.12g')


if __name__=='__main__':
    if not __debug__:raise RuntimeError('Run with assertions enabled')
    run(Path(sys.argv[1]))
