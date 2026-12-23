"""Reconstruct eligible clocks, labels, inputs and settlements independently of the mix pipeline."""
from lock_mix import (HERE,FIRST,RISK,old,source,MARKETS,np,pd,read,sys,Path,json,check,
                      ProcessPoolExecutor,get_context)
from verify_flow import spot_archives
from audit_approach import walk,prior,eq

KEYS = 'r5 r15 r60 r240 rv share loc60 loc240 spot spot_change perp perp_change'.split()
LAG = KEYS[:8]+['lag_'+col for col in KEYS[8:]]


def fields(b,x,c,um,j,u):
    q = pd.DataFrame(dict(j=j,t=b.t.values[j],day=j//288,u=u))
    assert (u*(c[j-1]-c[j-12])*2000>=3*c[j-12]).all()
    for n in [1,3,12,48]:
        q['r'+str(5*n)] = (c[j]-c[j-n])*u*10000/c[j-n]
    hours = c[j[:,None]+np.arange(-12,1)]
    q['rv'] = 1e4*np.sqrt(((np.diff(hours)/hours[:,:-1])**2).sum(1))
    q['share'] = (b.volume.rolling(3).sum()/b.volume.rolling(12).sum()).values[j]
    for n in [12,48]:
        h,l = b.high.rolling(n).max().values[j],b.low.rolling(n).min().values[j]
        q['loc'+str(n*5)] = np.where(h>l,2*(b.close.values[j]-l)/(h-l)-1,0)*u
    for name,market in [('spot',SPOT),('perp',um)]:
        for lag,prefix in [(1,''),(2,'lag_')]:
            stamps = q.t.to_numpy()[:,None]-300000*np.arange(lag+11,lag-1,-1)
            f = market.reindex(stamps.ravel())[['volume','buy']].to_numpy().reshape(-1,12,2)
            def flow(block):
                total,buy = block.sum(1).T
                return np.where(total>0,(buy-(total-buy))*u/total,np.nan)
            now = flow(f[:,9:])
            q[prefix+name] = now
            q[prefix+name+'_change'] = now-flow(f[:,:9])
    q['usable'] = np.isfinite(q.values).all(1)&np.isfinite(x.values[j]).all(1)
    return q


def fit_labels(m,v,stop,j):
    start = 275*288
    ids = np.flatnonzero(v[start:stop-12])+start
    _,fm,touch,close,_ = prior.scan(m,ids,0,89)
    use = (touch==close)&(touch!=0)
    w = pd.DataFrame(dict(j=ids[use],side=touch[use],touch=(ids[use]+1)*300000+fm[use]*60000))
    first = {i:abs(stamp) for stamp,idxs in prior.partition(w,30).items() for i in idxs}
    enough = w.j.map(first)>=(w.j+1)*300000+720000
    valid = prior.scan(m,w.j.values,2,89)[0]==w.side
    return w[enough&valid].set_index('j').side.reindex(j,fill_value=0).values


def settlement(k,y,b,m,v,x,q,group):
    w = group(old.WAVE/'results/members.csv.gz')
    f = group(HERE/'results/ledger.csv.gz')
    prior.labels(b,m,v,x,w)
    prior.verify_ledger(k,y,m,b,v,f,w)
    labels = ['away','guard','mix','direct','strict','slow']
    before = group(RISK/'results/ledger.csv.gz')
    eq(before.t,q.t)
    eq(-q.u,q.away)
    eq(before.side*before.guard,q.guard)
    assert len(f)==sum((q[s]!=0).sum() for s in labels)
    for name in labels:
        sent = q[q[name]!=0]
        actual = f[f.method==name]
        for col in ['j','t','day','u','raw_direct','score_mix','p_launch']:
            eq(sent[col],actual[col])
        eq(sent[name],actual.side)
        if name in ('away','guard'):
            prev = before if name=='away' else before[before.guard]
            for col in ['entry89','entry15','exit','gross89','correct89','net89','stress89','joint89']:
                eq(actual[col],prev[col])
    idx = f.j.values*5+5
    eq(m[idx+59,3],f.exit)
    for d,offset in [('89',2),('15',1)]:
        price = m[idx+offset,0].astype('int64')
        eq(f['entry'+d],price)
        move = (f.exit-price)*f.complete
        for name,direction in [('fade',-f.u),('trend',f.u),('plain',f.raw_direct)]:
            eq(f[name+d],move*direction>0)
        eq(f['gain'+d],(f.side*move*10000>=50*price)&f.complete)
        eq(f['loss'+d],(f.side*move*10000<=-50*price)&f.complete)
        eq(f['launch'+d],f.j.isin(w.j[w.ready&w['valid'+d]]))
    return len(f),len(w)


def audit(case):
    k,y = case
    def group(path):
        a = read(path)
        return a[(a.venue==k)&(a.year==y)].reset_index(drop=True)
    b,m,v,x = old.data(k,y)
    fut,_,_,vol,_ = (source.markets.market if y==2026 else source.tape)('bn',y)
    um = pd.DataFrame(vol,index=fut.t,columns=['volume','buy'])
    c = np.rint(b.close.values*10000)
    report = dict(venue=k,year=y,training=0,clocks=0,ledger=0,members=0)
    train = None
    if y<=2023:
        stop = 288*(635 if y==2022 else 455)
        ids = np.flatnonzero(b.t.values%900000==0)
        ids = ids[(ids>=275*288)&(ids+12<stop)]
        change = c[ids-1]-c[ids-12]
        j = ids[(abs(change)*2000>=3*c[ids-12])&v[ids]]
        a = fields(b,x,c,um,j,np.sign(c[j-1]-c[j-12]))
        a['event'] = fit_labels(m,v,stop,j)
        a['sign'] = np.sign(c[j+12]-m[5*j+7,0])
        train = a[a.usable].copy().assign(venue=k,year=y)
        ref = group(HERE/'locked/training.csv.gz')
        for col in ['j','t','u','event','sign']:
            eq(train[col],ref[col])
        report['training'] = len(train)
    if y>=2023:
        records = group(FIRST/'locked/decisions.csv.gz')
        records = records[records.line=='prior']
        walk(b,x,y,'prior',records)
        sent = records[records.state=='sent']
        if y==2023:
            sent = sent[(sent.j>=455*288)&(sent.j+12<635*288)]
        q = group(HERE/'locked'/('calibration.csv.gz' if y==2023 else 'calls.csv.gz'))
        a = fields(b,x,c,um,sent.j.values,sent.u.values)
        for col in a.columns:
            eq(a[col],q[col])
        report['clocks'] = len(a)
        if y>=2024:
            report['ledger'],report['members'] = settlement(k,y,b,m,v,x,q,group)
    print(report,flush=True)
    return report,train


def scores(h,z):
    result = {}
    for name,p in h['heads'].items():
        if 'const' in p:
            result[name] = np.full(len(z),p['const'])
        else:
            result[name] = 1/(1+np.exp(-z@p['coef']-p['bias']))
    for key in ('up','down'):
        fallback = result['rest_'+key]
        result['mix_'+key] = fallback+result['launch']*(result['launch_'+key]-fallback)
    return result


def verify_models(train):
    cal = read(HERE/'locked/calibration.csv.gz')
    test = read(HERE/'locked/calls.csv.gz')
    models = json.loads((HERE/'locked/models.json').read_text())
    assert train.t.max()+3600000<cal.t.min() and cal.t.max()+3600000<test.t.min()
    for (k,u),q in test.groupby(['venue','u']):
        def group(x):
            return x[(x.venue==k)&(x.u==u)&x.usable]
        t,a = group(train),group(cal)
        h = models[f'{k}_{u}']
        assert h['active'] and h['columns']==KEYS and len(t)==h['n']>=500 and len(a)==h['cal']>=8
        assert h['cal_first']==a.t.min() and h['cal_last']==a.t.max() and h['maturity']==t.t.max()+3600000
        mu = t[KEYS].mean().values
        sd = t[KEYS].std(ddof=0).replace(0,1).values
        eq(mu,h['center'])
        eq(sd,h['scale'])
        def norm(frame,cols=KEYS):
            return np.clip((frame[cols].values-mu)/sd,-5,5)
        z = norm(t)
        p = scores(h,z)
        event = t.event.to_numpy()!=0
        assert h['events']==event.sum() and min(sum(event),sum(~event))>=50
        errors = []
        for name,head in h['heads'].items():
            use = np.ones(len(t),bool)
            truth = event
            if '_' in name:
                state,side = name.split('_')
                truth = t.sign.values==(1 if side=='up' else -1)
                if state!='direct':
                    use = event if state=='launch' else ~event
            if 'const' in head:
                assert len(np.unique(truth[use]))==1 and head['const']==(sum(truth[use])+1)/(use.sum()+2)
                continue
            e = p[name][use]-truth[use]
            errors.append(np.max(np.abs(np.r_[e@z[use]+100*np.asarray(head['coef']),e.sum()]))/len(e))
        assert len(h['heads'])==7 and max(errors)<1e-6
        s = scores(h,norm(a))
        pred = scores(h,norm(q))
        for key,val in pred.items():
            eq(val,q['p_'+key])
        for name in ['direct','mix','strict','raw_direct','slow']:
            key = 'direct' if 'direct' in name else 'mix'
            uv,dv = key+'_up',key+'_down'
            cut = pd.Series(np.maximum(s[uv],s[dv])).quantile(.5)
            eq(cut,h['cuts'][key])
            cut = 0 if name=='raw_direct' else max(.7,cut) if name=='strict' else cut
            vals = scores(h,norm(q,LAG)) if name=='slow' else pred
            top = np.maximum(vals[uv],vals[dv])
            eq(top,q['score_'+name])
            eq((top>=cut)*q.usable*np.sign(vals[uv]-vals[dv]),q[name])
        yield dict(venue=k,u=u,train=len(t),events=sum(event),cal=len(a),test=len(q),
                   max_gradient=max(errors),threshold=h['cuts']['mix'],max_score=q.score_mix.max())


if __name__=='__main__':
    check('FORECAST','RESULTS')
    SPOT = spot_archives(Path(sys.argv[1]))
    with ProcessPoolExecutor(2,mp_context=get_context('fork')) as workers:
        items = list(workers.map(audit,MARKETS))
    reports = pd.DataFrame([r for r,_ in items])
    models = pd.DataFrame(verify_models(pd.concat([t for _,t in items if t is not None],ignore_index=True)))
    out = Path(sys.argv[2])
    out.mkdir(exist_ok=False)
    reports.to_csv(out/'paths.csv',index=False)
    models.to_csv(out/'models.csv',index=False)
    print(models.to_string(index=False))
