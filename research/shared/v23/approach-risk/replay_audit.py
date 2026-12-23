"""Second implementation of predictors, fitting checks, receipt timing and settlement."""
from freeze_risk import (HERE,FIRST,old,np,pd,sys,read,pin,Path,json,MARKETS,source,
                         ProcessPoolExecutor,get_context)
from verify_flow import spot_archives
from audit_approach import walk, prior, eq

KEYS = ['r4','r1','rv','share','gap','spot','spot_change','perp','perp_change']
SLOW = KEYS[:5]+['slow_'+key for key in KEYS[5:]]


def one_market(case):
    k,y = case
    def subset(path):
        q = read(path)
        return q[(q.venue==k)&(q.year==y)&q.line.eq('prior')].reset_index(drop=True)
    events = subset(FIRST/'locked/decisions.csv.gz')
    train = y<=2023
    rows = subset(HERE/'locked'/('training.csv.gz' if train else 'predictions.csv.gz'))
    b,m,v,x = old.data(k,y)
    walk(b,x,y,'prior',events)
    sent = events[events.state=='sent'].rename(columns={'side':'previous'}).reset_index(drop=True)
    pd.testing.assert_frame_equal(sent,rows[sent.columns])
    eq(rows.side,-rows.u)
    fut,_,_,volume,_ = (source.markets.market if y==2026 else source.tape)('bn',y)
    um = pd.DataFrame(volume,index=fut.t,columns=['volume','buy'])
    closes = np.rint(b.close.values*10000).astype('int64')
    sizes = b.volume.values
    active = 0
    if not train:
        assert rows.base.all()
        ledger = subset(HERE/'results/ledger.csv.gz')
        pd.testing.assert_frame_equal(ledger[rows.columns],rows)
        w = read(old.WAVE/'results/members.csv.gz')
        w = w[(w.venue==k)&(w.year==y)].reset_index(drop=True)
        prior.labels(b,m,v,x,w)
        prior.verify_ledger(k,y,m,b,v,ledger,w)
    for row in rows.itertuples():
        j = row.j
        assert row.t==b.t.iat[j] and row.side==-row.u
        c = closes[j]
        steps = np.diff(closes[j-12:j+1])/closes[j-12:j]
        env = [10000*row.u*(c-closes[j-a])/closes[j-a] for a in (48,12)]
        env.extend([1e4*np.sqrt(sum(steps**2)),sum(sizes[j-2:j+1])/sum(sizes[j-11:j+1]),
                    abs(2*c-row.level2)*10000/row.level2])
        ready = True
        for lag,columns in [(1,KEYS),(2,SLOW)]:
            terms = list(env)
            timestamps = row.t-np.arange(lag+11,lag-1,-1)*300000
            assert timestamps[-1]<=row.t-300000
            for market in [SPOT,um]:
                block = market.reindex(timestamps)[['volume','buy']].to_numpy()
                def pressure(slice_):
                    total,buy = block[slice_].sum(0)
                    return row.u*(buy-(total-buy))/total if total>0 else np.nan
                late = pressure(slice(9,12))
                terms.extend([late,late-pressure(slice(9))])
            eq(terms,[getattr(row,key) for key in columns])
            ready = ready and np.isfinite(terms).all()
        assert row.eligible==ready
        i = 5*j+5
        final = closes[j+12]
        if train:
            assert v[j]==row.known
            delta = row.side*(final-int(m[i+2,0]))
            assert row.right==(row.known and delta>0)
            assert row.large==(row.known and delta*10000<=-50*int(m[i+2,0]))
            active += int(row.eligible and row.known)
            continue
        a = ledger.iloc[row.Index]
        assert a['exit']==m[i+59,3] and a.signal==c
        o,h,l,close = [int(z) for z in m[i]]
        valid = l>0 and h>=max(o,close) and l<=min(o,close)
        def touches(bar):
            return int(bar[1])*2>=row.level2 if row.u==1 else int(bar[2])*2<=row.level2
        reason = ('hit' if touches(m[i]) else 'clear') if valid else 'bad'
        assert reason==row.first_minute and row.receipt==(row.guard and reason=='clear')
        for d,n in [('15',1),('89',2)]:
            entry = int(m[i+n,0])
            assert entry==a['entry'+d]
            clean = v[j] and not any(touches(z) for z in m[i:i+n])
            assert a['untouched'+d]==clean
            assert a['clear'+d]==(clean and (entry*2-row.level2)*row.u<0)
            assert a['large'+d]==(v[j] and 10000*row.side*(final-entry)<=-50*entry)
            for flag,side in [('old',row.previous),('toward',row.u),('away',row.side)]:
                assert a[flag+d]==(v[j] and side*(final-entry)>0)
        active += int(row.guard)
    print(k,y,len(rows),active,flush=True)
    return dict(venue=k,year=y,phase='fit' if train else 'test',rows=len(rows),active=active,
                waves_checked=0 if train else len(w),unknown=0 if train else int(sum(~ledger.complete)))


def model_audit():
    train = read(HERE/'locked/training.csv.gz')
    test = read(HERE/'locked/predictions.csv.gz')
    models = json.loads((HERE/'locked/models.json').read_text())
    assert train.t.max()+3600000<test.t.min()
    for (k,s),q in test.groupby(['venue','side']):
        t = train[(train.venue==k)&(train.side==s)&train.known&train.eligible]
        h = models[f'{k}_{s}']
        assert len(t)==h['n']>=40 and h['active']
        assert t.t.max()+3600000==h['maturity']<q.t.min()
        assert int(t.large.sum())==h['large'] and int(t.right.sum())==h['correct']
        cols = t[KEYS]
        std = cols.std(ddof=0).replace(0,1)
        eq(cols.mean(),h['mean'])
        eq(std,h['scale'])
        def norm(df,keys):
            return np.maximum(-5,np.minimum(5,(df[keys].to_numpy()-cols.mean().to_numpy())/std.to_numpy()))
        z = norm(t,KEYS)
        def score(name,matrix):
            p = h[name]
            if 'const' in p:
                return np.full(len(matrix),p['const'])
            return 1/(1+np.exp(-np.dot(matrix[:,:len(p['coef'])],p['coef'])-p['bias']))
        errors = []
        for tag,truth,width in [('direction',t.right,9),('regime',t.right,5),('loss',t.large,9)]:
            model = h[tag]
            if 'const' in model:
                assert truth.nunique()==1 and model['const']==(truth.sum()+1)/(len(t)+2)
                continue
            e = score(tag,z)-truth.values
            residual = np.r_[z[:,:width].T@e+100*np.array(model['coef']),sum(e)]
            errors.append(max(abs(residual))/len(t))
        assert max(errors,default=0)<1e-6
        def values(a,matrix):
            p = score('direction',matrix)
            return dict(quiet=-a.rv.values,regime=score('regime',matrix),direction=p,guard=p-score('loss',matrix))
        thresholds = {tag:float(pd.Series(a).quantile(.5)) for tag,a in values(t,z).items()}
        for key in thresholds:
            eq(thresholds[key],h['cuts'][key])
        thresholds['stale'] = thresholds['guard']
        scores = values(q,norm(q,KEYS))
        scores['stale'] = values(q,norm(q,SLOW))['guard']
        eq(score('loss',norm(q,KEYS)),q.s_loss)
        for key,a in scores.items():
            eq(a,q['s_'+key])
            eq((a>=thresholds[key])&q.eligible,q[key])
        yield dict(venue=k,side=s,train=len(t),test=len(q),maturity=h['maturity'],
                   first_test=q.t.min(),max_gradient=max(errors,default=0))


if __name__=='__main__':
    pin('FORECAST','RESULTS')
    out = Path(sys.argv[2])
    out.mkdir(exist_ok=False)
    pd.DataFrame(model_audit()).to_csv(out/'models.csv',index=False)
    SPOT = spot_archives(Path(sys.argv[1]))
    with ProcessPoolExecutor(2,mp_context=get_context('fork')) as workers:
        pd.DataFrame(list(workers.map(one_market,MARKETS))).to_csv(out/'paths.csv',index=False)
