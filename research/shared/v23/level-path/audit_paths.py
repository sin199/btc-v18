"""Rebuild candidate sets by walking time, and verify fits, paths and settlement separately."""
from lock_paths import (HERE,old,read,pd,np,sys,Path,CASES,check,json,ProcessPoolExecutor)
from audit_approach import prior,eq

KEYS = 'gap previous width age density r5 r60 r240 location rv share efficiency'.split()
STATES = [-3,-2,-1,0,1,2]


def independent_clock(b,x,valid,y,clock):
    # Test both sides one candle at a time. Stop observing a level on first contact.
    bar = np.rint(b[['open','high','low','close']].fillna(0).values*1e4).astype('int64')
    ready = np.isfinite(x.values).all(1)
    o,h,l,c = bar.T
    good = (np.isfinite(b.volume.values)&(b.volume.values>0)&(l>0)&(l<=np.minimum(o,c))&(h>=np.maximum(o,c)))
    rows = []
    fit = clock=='fit'
    starts = range(79200+(144 if clock=='12h' else 0),len(c)-12,12 if fit else 288)
    high = pd.Series(h).rolling(288).max().values
    low = pd.Series(l).rolling(288).min().values
    prev = -100
    for a in starts:
        if not all(good[a-288:a]):
            continue
        top,bottom = int(high[a-1]),int(low[a-1])
        live_h = 400*c[a-1]<399*top
        live_l = 400*c[a-1]>401*bottom
        for j in range(a,min(a+288,len(c)-12)):
            if not (live_h or live_l) or not good[j]:
                break
            up = live_h and 400*h[j]>=399*top
            dn = live_l and 400*l[j]<=401*bottom
            if not up and not dn:
                continue
            if up and dn:
                break
            if up:
                live_h = False
                u,line = 1,top
            else:
                live_l = False
                u,line = -1,bottom
            if not ready[j] or h[j]==l[j] or (h[j]>=top if up else l[j]<=bottom):
                continue
            gap = abs(c[j]-line)
            if 1000*gap<line or 250*gap>line or u*(c[j-1]-c[j-12])*2000<3*c[j-12]:
                continue
            if up:
                follow = c[j]>max(o[j],c[j-48]) and 3*c[j]>=2*h[j]+l[j]
                reject = c[j]<o[j] and 3*c[j]<=h[j]+2*l[j] and h[j]+c[j]>=2*o[j]
            else:
                follow = c[j]<min(o[j],c[j-48]) and 3*c[j]<=h[j]+2*l[j]
                reject = c[j]>o[j] and 3*c[j]>=2*h[j]+l[j] and l[j]+c[j]<=2*o[j]
            if not follow and not reject:
                continue
            if fit:
                if not valid[j]:
                    continue
            else:
                if j-prev<12 or prev>=a:
                    continue
                prev = j
                if y in [2024,2025] and j//288 in [364,454] and j%288>=276:
                    continue
            rows.append((a,j,u,line,u if follow else -u))
    return np.asarray(rows)


def verify_inputs(q,b,m,fit):
    prices = np.rint(b[['high','low','close']].values*10000).astype('int64')
    h,l,c = prices.T
    v = b.volume.values
    attrs = []
    for r in q.itertuples():
        j,a,s,p = r.j,r.a,r.u,r.level
        history = prices[a-288:a]
        levels = history[:,0 if s==1 else 1]
        idx = np.where(levels==p)[0].max()
        n = sum(abs(levels-p)*10000<=25*p)
        local = c[j-48:j+1]
        moves = np.diff(local)
        past = np.sum(abs(moves))
        assert r.t==b.t.iat[j] and r.reason==('follow' if r.shape==r.u else 'reject')
        attrs.append([abs(c[j]-p)*10000/p,abs(c[a-1]-p)*10000/p,
                     (max(history[:,0])-min(history[:,1]))*10000/p,287-idx,n/288,
                     *[s*(c[j]/c[j-n]-1)*10000 for n in [1,12,48]],
                     s*(2*(c[j]-l[j])/(h[j]-l[j])-1),
                     np.linalg.norm(moves[-12:]/local[-13:-1])*10000,
                     sum(v[j-2:j+1])/sum(v[j-11:j+1]),s*sum(moves)/past if past else 0])
    eq(q[KEYS].values,attrs)
    if fit:
        assert not q.duplicated(['a','u']).any()
        eq(q.weight,1/q.t.map(q.t.value_counts()))
        eq(q.state,truth(q,m,2)[0])


def truth(q,m,offset):
    values,touched = [],[]
    for r in q.itertuples():
        segment = m[(r.j+1)*5:(r.j+13)*5].astype('int64')
        s = r.u
        edge = s*r.level
        high = segment[:,1] if s==1 else -segment[:,2]
        price = int(segment[offset,0])
        final = s*int(segment[-1,3])
        delta = final-s*price
        code = int(np.sign(delta))
        if 2000*delta>=3*price and min(final,s*segment[-6,3])>edge:
            code = 2
        if 2000*delta<=-3*price and final<edge:
            code = -3 if high.max()>=edge else -2
        values.append(code)
        touched.append(high[:offset].max()>=edge)
    return np.array(values),np.array(touched)


def inspect(case):
    k,y = case
    def group(file):
        data = read(file)
        return data[(data.venue==k)&(data.year==y)].reset_index(drop=True)
    b,m,v,x = old.data(k,y)
    fit = y<=2023
    q = group(HERE/'locked'/('training.csv.gz' if fit else 'calls.csv.gz'))
    for clock in (['fit'] if fit else ['0h','12h']):
        rows = independent_clock(b,x,v,y,clock)
        a = q[q.clock==clock]
        eq(a[['a','j','u','level','shape']].values,rows)
    verify_inputs(q,b,m,fit)
    report = dict(venue=k,year=y,rows=len(q),unique_times=q.t.nunique(),ledger=0,members=0)
    if not fit:
        prev = group(HERE.parent/'minute-reaction/locked/calls.csv.gz')
        eq(q.t[q.clock=='0h'],prev.t[prev.clock=='original'])
        assert not q.duplicated(['clock','j']).any()
        w = group(old.WAVE/'results/members.csv.gz')
        f = group(HERE/'results/ledger.csv.gz')
        prior.labels(b,m,v,x,w)
        prior.verify_ledger(k,y,m,b,v,f,w)
        assert len(f)==5*len(q)
        report.update(ledger=len(f),members=len(w))
        for method in ['path','binary','away','toward','shape']:
            a = f[f.method==method]
            assert a.clock.tolist()==q.clock.tolist() and a.reason.tolist()==q.reason.tolist()
            eq(a.side,q[method])
            eq(a.same,q.j.duplicated(keep=False))
            for key in ['t','j','level','u','shape','path','binary','away','toward']:
                eq(a[key],q[key])
        for d,off in [('89',2),('15',1)]:
            eq(f['entry'+d],m[5*f.j.values+5+off,0])
            state,touched = truth(f,m,off)
            eq(f['state'+d],np.where(f.complete,state,np.nan))
            eq(f['touched'+d],touched&f.complete)
        eq(f.exit,m[5*f.j.values+64,3])
        ref = group(HERE.parent/'minute-reaction/results/ledger.csv.gz')
        base = ref[(ref.method=='away')&(ref.clock=='original')]
        local = f[(f.method=='away')&(f.clock=='0h')]
        for key in ['t','side','net89','early89','joint89']:
            eq(base[key],local[key])
    print(report,flush=True)
    return report


def calc(f,h):
    z = np.maximum(-5,np.minimum(5,(f[KEYS].values-h['center'])/h['scale']))
    a = h['path']
    weights = np.vstack([np.exp(z@beta+b) for beta,b in zip(a['coef'],a['intercept'],strict=True)]).T
    probabilities = weights/weights.sum(1,keepdims=True)
    b = h['binary']
    score = 1/(1+np.exp(-z@b['coef'][0]-b['intercept'][0]))
    return z,probabilities,score


def models():
    t = read(HERE/'locked/training.csv.gz')
    q = read(HERE/'locked/calls.csv.gz')
    models = json.loads((HERE/'locked/models.json').read_text())
    assert t.t.max()+3600000<q.t.min()
    for (k,u),a in q.groupby(['venue','u']):
        train = t[(t.venue==k)&(t.u==u)]
        h = models[f'{k}_{u}']
        assert h['n']==len(train) and h['mature']==train.t.max()+3600000<a.t.min()
        w = train.weight.values
        eq(w.sum(),h['effective'])
        x = train[KEYS].values
        mu = w@x/w.sum()
        eq(mu,h['center'])
        eq(np.sqrt(w@((x-mu)**2)/w.sum()),h['scale'])
        for i in STATES:
            eq(w[train.state==i].sum()/w.sum(),h['freq'][str(i)])
        z,p,b = calc(train,h)
        classes = np.array(h['path']['classes'])
        assert np.array_equal(classes,np.unique(train.state))
        target = train.state.values[:,None]==classes
        errors = []
        for name,res in [('path',p-target),('binary',(b-(train.state>0).values)[:,None])]:
            err = res*w[:,None]
            grad = err.T@z+20*np.asarray(h[name]['coef'])
            errors.append(np.max(abs(np.c_[grad,err.sum(0)]))/sum(w))
        assert max(errors)<1e-6,errors
        _,prob,score = calc(a,h)
        for state in STATES:
            eq(a['p'+str(state)],prob[:,classes==state].sum(1))
        up = prob[:,classes>0].sum(1)
        down = prob[:,classes<0].sum(1)
        eq(a.up_line,up)
        eq(a.back,down)
        eq(a.bin_score,score)
        eq(a.path,np.where(up>down,u,-u))
        eq(a.binary,np.where(score>.5,u,-u))
        eq(a.away,-a.u)
        eq(a.toward,a.u)
        yield dict(venue=k,u=u,train=len(train),weight=sum(w),predictions=len(a),max_gradient=max(errors))


if __name__=='__main__':
    check('FORECAST','RESULTS')
    fits = pd.DataFrame(models())
    with ProcessPoolExecutor(2) as pool:
        markets = pd.DataFrame(list(pool.map(inspect,CASES)))
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    fits.to_csv(out/'models.csv',index=False)
    markets.to_csv(out/'markets.csv',index=False)
    print(fits.to_string(index=False))
