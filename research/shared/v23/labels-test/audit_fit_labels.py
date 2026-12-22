"""Verify per-target training inputs and independently refit every new directional head."""
from fit_labels import (HERE, LEAD, Path, sys, GROUPS, D, H, STEP, TARGETS, ProcessPoolExecutor,
                         market, clocks, np, pd, json, pin, read)
from audit_timing import scan, tree_prob
from audit_models import historical, targets
from sklearn.ensemble import HistGradientBoostingClassifier
from hashlib import sha256


def check(group):
    venue, year = group
    b,m,valid,x = market(venue,year)
    z = clocks(b,x)
    ready = np.isfinite(z.values).all(axis=1)
    days = range(275,len(b)//D,30)
    last = (days[-1]-60)*D
    historical_windows = historical(m,valid,last)
    j = np.flatnonzero(valid[:last-H] & ready[:last-H])
    a, c = [scan(m[:last*5],j,offset,15)[0] for offset in (0,1)]
    window = pd.Series(np.where(a==c,a,0),index=j)
    expiry = pd.Series(np.sign(b.close.values[j+H] - m[(j+1)*5+1,0]/10000.),index=j)
    calls = read(HERE/'predictions/calls.csv.gz').query('venue == @venue and year == @year')
    training = read(HERE/'predictions/training.csv').query('venue == @venue and year == @year')
    asserts = []
    for day in days:
        lo, stop = (day-275)*D, (day-60)*D
        past = j[(j >= lo) & (j+H < stop)]
        q = calls[calls.block == day]
        assert len(q) and q.t.min()>b.t.iat[past[-1]+H]+60*D*STEP
        testing = z.values[q.j]
        train = z.values[past]
        labels = {'wave':targets(historical_windows,lo,stop,past),
                  'window':window.loc[past].values,'expiry':expiry.loc[past].values}
        for name in TARGETS:
            block = f'{venue}-{year}-{day}'
            file = LEAD/'predictions/models'/f'{block}.json' if name == 'wave' else (
                   HERE/'predictions/models'/f'{block}-{name}.json')
            m0 = json.loads(file.read_text())
            registration = training.query('day == @day and model == @name')
            assert len(registration) == 1
            r = registration.iloc[0]
            y = labels[name]
            signature = sha256(np.asarray([past,y],dtype='<i4').T.tobytes()).hexdigest()
            assert r.train_hash == m0['train_hash'] == signature
            assert m0['features'] == list(z)
            assert (len(past),past[0],past[-1],sum(y==1),sum(y==-1)) == (r.n_train,r['first'],r['last'],r.up,r.down)
            probs = []
            max_diff = 0.
            for side in (1,-1):
                head = m0['heads'][str(side)]
                assert head['samples'] == len(past) and head['positive'] == sum(y==side)
                portable = tree_prob(head,testing)
                if name == 'wave':
                    # The prior independent re-fit is pinned. Re-scan labels and traverse its trees.
                    probs.append(portable)
                    continue
                clf = HistGradientBoostingClassifier(learning_rate=.06, max_depth=3, max_iter=80,
                         min_samples_leaf=100, l2_regularization=2, max_bins=63, random_state=23,
                         early_stopping=False).fit(train,(y==side).astype(int))
                # Reconstruct stable binary softmax for exact ties.
                logit = clf.decision_function(testing)
                mx = np.maximum(0,logit)
                numerator = np.exp(logit-mx)
                p = numerator/(np.exp(-mx)+numerator)
                np.testing.assert_allclose(portable,p,atol=2e-14,rtol=0)
                max_diff = max(max_diff,abs(portable-p).max())
                probs.append(p)
            stored = q[[name+'_up',name+'_down']].values
            np.testing.assert_allclose(stored,np.array(probs).T,atol=2e-14,rtol=0)
            ranked = np.sign(stored[:,0]-stored[:,1])
            np.testing.assert_array_equal(np.where(ranked,ranked,q.dual),q[name])
            asserts.append(dict(venue=venue,year=year,day=day,model=name,train=len(past),test=len(q),
                                positive_up=sum(y==1),positive_down=sum(y==-1),max_error=max_diff))
    print(venue,year,'training grid and predictions verified',flush=True)
    return asserts


if __name__ == '__main__':
    pin('PREDICTIONS')
    with ProcessPoolExecutor(max_workers=3) as pool:
        rows = [r for part in pool.map(check,GROUPS) for r in part]
    pd.DataFrame(rows).to_csv(Path(sys.argv[1]),index=False)
