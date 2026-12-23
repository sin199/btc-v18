"""Independent clock, features, fitted-optimality and chronological cash settlement checks."""
from lock_reaction import (HERE,MIX,FIRST,REV,old,read,source,MARKETS,pd,np,sys,Path,json,
                           pin,ProcessPoolExecutor,get_context)
import audit_mix as check_old
from audit_approach import prior,eq,walk

KEYS = check_old.KEYS+['step_bp','step_scaled','break_close','overshoot','pullback','position']
RULES = 'away toward hour minute edge direct react mix direct50 react50 direct90 react90'.split()


def reselect(q,y):
    originals = q[q.state=='sent'].copy()
    originals['clock'] = 'original'
    if y==2023:
        return originals[originals.j.between(455*288,635*288-13)]
    last = 0
    reserved = set()
    silent = []
    for r in q[q.reason=='mixed'].sort_values('t').itertuples():
        utc = (r.t-1)//86400000
        if utc in reserved or r.t-last<3600000:
            continue
        reserved.add(utc)
        last = r.t
        if y in [2024,2025] and r.day in [364,454] and r.j%288>=276:
            continue
        silent.append(r.Index)
    return pd.concat([originals,q.loc[silent].assign(clock='mixed')]).sort_values('t')


def extra(b,m,j,u):
    price = np.rint(b.close.to_numpy()[j]*1e4)
    high = np.rint(b.high.to_numpy()[j]*1e4)
    low = np.rint(b.low.to_numpy()[j]*1e4)
    # Mirroring both charts makes the target extreme the maximum in oriented coordinates.
    oriented = u[:,None]*np.c_[high,low]
    limit = oriented.max(1)
    scale = np.ptp(oriented,axis=1)
    first = m.reshape(len(b),5,4)[j+1,0].astype(float)
    ok = (first.min(1)>0)&(first.min(1)==first[:,2])&(first.max(1)==first[:,1])
    new = first[:,3]*u
    tail = first[:,1:3]*u[:,None]
    maximum,minimum = tail.max(1),tail.min(1)
    d = new-u*price
    with np.errstate(divide='ignore',invalid='ignore'):
        def scaled(z):
            return np.where(scale==0,0,z/scale)
        values = np.c_[d/price*10000,scaled(d),scaled(new-limit),np.maximum(scaled(maximum-limit),0),
                       scaled(maximum-new),np.where(maximum>minimum,2*(new-minimum)/(maximum-minimum)-1,0)]
    return values,ok,first,limit*u


def paths(k,y,b,m,x,v,group,forecasts):
    w = group(old.WAVE/'results/members.csv.gz')
    prior.labels(b,m,v,x,w)
    waves = {j:wave for wave,ids in prior.partition(w,30).items() for j in ids}
    eq(w.j.map(waves),w.wave)
    w['valid149'] = (w.wave.abs()-w.t>=780000)&(prior.scan(m,w.j.values,3,149)[0]==w.side)
    for d,lag in [(15,1),(89,2)]:
        eq(w['valid'+str(d)],(w.wave.abs()-w.t>=60000*(10+lag))&(w['second'+str(d)]==w.side))
    f = group(HERE/'results/ledger.csv.gz')
    fills = prior.cash(k,y,b)
    assert len(f)==forecasts[RULES].ne(0).sum().sum()
    for tag in RULES:
        expected = forecasts[forecasts[tag]!=0]
        actual = f[f.method==tag]
        assert expected.clock.tolist()==actual.clock.tolist()
        for col in ['t','u','day','j','level2','signal','raw_direct','away','toward','hour','minute','edge','touched']:
            eq(expected[col],actual[col])
        eq(expected[tag],actual.side)
    opps = {}
    for delay in ['15','89','149']:
        a = w[w.ready&w['valid'+delay]]
        opps[delay] = dict(zip(a.j,a.side))
    marks = np.rint(b.close.values*10000)
    for row in f.itertuples():
        i = row.j
        assert row.t==b.t.iat[i] and row.complete==v[i] and row.wave==waves.get(i,0)
        assert row.exit==m[5*i+64,3]
        assert row.early15==(opps['15'].get(i)==row.side)
        for d,off in [('89',2),('149',3)]:
            def val(key):
                return getattr(row,key+d)
            buy = row.t+off*60000
            at = (buy-b.t.iat[0])//60000+5
            price = int(m[at,0])
            assert price==val('price')
            if not v[i]:
                assert all(np.isnan(val(k)) for k in ['fund','gross','net','stress'])
                assert not any(val(k) for k in ['held','gain','loss','early','joint','right','onset','hit'])
                continue
            past = m[at-off:at].astype("int64")
            reached = past[:,1].max()*2>=row.level2 if row.u==1 else past[:,2].min()*2<=row.level2
            assert val('hit')==reached
            delta = row.side*(marks[i+np.array([6,9,12])]-price)
            whole = delta.min()>0
            end = delta[-1]
            caught = opps[d].get(i)==row.side
            assert row.exit==marks[i+12]
            assert val('onset')==(i in opps[d]) and val('early')==caught
            assert val('gain')==(10000*end>=50*price) and val('loss')==(10000*end<=-50*price)
            assert val('right')==(end>0) and val('held')==whole
            assert val('joint')==(caught and whole and 10000*end>14*price)
            cash = row.side*sum(money for time,money in fills.items() if buy<time<=row.t+3600000)
            bundle = end/10000-cash
            for amount,key in [(7,'net'),(15,'stress')]:
                after = (bundle-amount*(price+row.exit)/1e8)*1.e8/price
                assert abs(val(key)-after)<1e-8
            assert abs(val('gross')-end*10000/price)<1e-9 and abs(val('fund')-cash*1.e8/price)<1e-8
    prev = group(MIX/'results/ledger.csv.gz')
    for new,baseline in [('away','away'),('direct50','direct')]:
        a = f[(f.method==new)&(f.clock=='original')]
        ref = prev[prev.method==baseline]
        for col in ['t','side','exit','net89','early89','joint89']:
            eq(a[col],ref[col])
    return len(w),len(f)


def verify(case):
    k,y = case
    def group(path):
        a = read(path)
        return a[(a.venue==k)&(a.year==y)].reset_index(drop=True)
    b,m,v,x = old.data(k,y)
    c = np.rint(b.close.values*10000)
    fut,_,_,qty,_ = (source.markets.market if y==2026 else source.tape)('bn',y)
    um = pd.DataFrame(qty,index=fut.t,columns=['volume','buy'])
    def inputs(a):
        j,u = a.j.values,a.u.values
        attributes = check_old.fields(b,x,c,um,j,u)
        z,ok,px,extreme = extra(b,m,j,u)
        for col,data in zip(KEYS[12:],z.T,strict=True):
            attributes[col] = data
        attributes['valid1'] = ok
        return attributes,px,extreme
    review = dict(venue=k,year=y,training=0,original=0,mixed=0,ledger=0,windows=0)
    training = None
    if y<=2023:
        a = group(MIX/'locked/training.csv.gz')
        training,_,_ = inputs(a)
        assert training.usable.all() and training.valid1.all() and v[a.j].all()
        ids = a.j.values
        eq(a.t,training.t)
        eq(a.sign,np.sign(c[ids+12]-m[(ids+1)*5+2,0]))
        training = training.assign(venue=k,year=y,sign=a.sign)
        review['training'] = len(a)
    if y>=2023:
        decisions = group(FIRST/'locked/decisions.csv.gz')
        prior_clock = decisions[decisions.line=='prior']
        walk(b,x,y,'prior',prior_clock)
        wanted = reselect(prior_clock,y)
        q = group(HERE/'locked'/('cal.csv.gz' if y==2023 else 'calls.csv.gz'))
        assert wanted.clock.tolist()==q.clock.tolist() and wanted.reason.tolist()==q.reason.tolist()
        for col in ['level2','t','u','hour','day','j']:
            eq(wanted[col],q[col])
        a,px,extreme = inputs(q)
        for col in a:
            eq(a[col],q[col])
        eq(px[:,1:],q[['m_high','m_low','m_close']].values)
        eq(extreme,q.extreme)
        eq(q.signal,c[q.j])
        eq(q.minute_end,q.t+60000)
        eq(q.expires,q.t+90000)
        eq(q.touched,q.valid1&np.where(q.u>0,q.m_high>=q.level2/2,q.m_low<=q.level2/2))
        review['original'] = sum(q.clock=='original')
        review['mixed'] = sum(q.clock=='mixed')
        if y>=2024:
            review['windows'],review['ledger'] = paths(k,y,b,m,x,v,group,q)
    print(review,flush=True)
    return review,training


def check_models(training):
    models = json.loads((HERE/'locked/models.json').read_text())
    older = json.loads((MIX/'locked/models.json').read_text())
    calls = read(HERE/'locked/calls.csv.gz')
    cal = read(HERE/'locked/cal.csv.gz')
    assert training.t.max()+3600000<cal.t.min() and cal.t.max()+3600000<calls.t.min()
    for (k,u),q in calls.groupby(['venue','u']):
        def group(f):
            return f[(f.venue==k)&(f.u==u)]
        a,t = group(cal),group(training)
        h,ref = models[f'{k}_{u}'],older[f'{k}_{u}']
        assert h['mature']==t.t.max()+3600000 and h['columns']==KEYS
        assert len(a)==h['cal_n']>=8 and len(t)==h['n']
        mu = t[KEYS].mean().values
        sd = t[KEYS].std(ddof=0).replace(0,1).values
        eq(mu,h['center'])
        eq(sd,h['sd'])
        def z(f):
            return np.maximum(-5,np.minimum(5,(f[KEYS].values-mu)/sd))
        worst = 0
        data = z(t)
        for direction,s in [('up',1),('down',-1)]:
            head = h[direction]
            def pred(matrix):
                return 1/(1+np.exp(-(matrix@head['coef']+head['bias'])))
            err = pred(data)-(t.sign.values==s)
            error = np.max(abs(np.r_[err.sum(),data.T@err+100*np.asarray(head['coef'])]))/len(t)
            assert error<1e-6
            worst = max(worst,error)
            for sample in [a,q]:
                eq(pred(z(sample)),sample['react_'+direction])
                orig = check_old.scores(ref,z(sample)[:,:12])
                for tag in ['direct','mix']:
                    eq(orig[tag+'_'+direction],sample[tag+'_'+direction])
        for tag in ['direct','mix','react']:
            for part in [a,q]:
                cols = [tag+'_up',tag+'_down']
                eq(part[cols].max(axis=1),part[tag+'_score'])
                ready = part.usable&(part.valid1 if tag=='react' else True)
                eq(ready*np.sign(part[cols[0]]-part[cols[1]]),part['raw_'+tag])
            valid = a.usable&(a.valid1 if tag=='react' else True)
            hist = np.sort(a.loc[valid,tag+'_score'])
            for qt in ([75] if tag=='mix' else [50,75,90]):
                key = tag if qt==75 else tag+str(qt)
                level = np.interp(qt*(len(hist)-1)/100,np.arange(len(hist)),hist)
                eq(level,h['cuts'][key])
                eq(q['raw_'+tag]*(q[tag+'_score']>=level),q[key])
        eq(-q.u,q.away)
        eq(q.u,q.toward)
        eq(q.edge,np.where(q.break_close>0,q.u,-q.u)*q.valid1)
        eq(q.minute,np.where(q.step_bp>0,q.u,-q.u)*q.valid1)
        yield dict(venue=k,u=u,train=len(t),cal=len(a),tested=len(q),max_gradient=worst,
                   react=h['cuts']['react'],direct=h['cuts']['direct'],mix=h['cuts']['mix'])


if __name__=='__main__':
    pin('FORECAST','RESULTS')
    check_old.SPOT = check_old.spot_archives(Path(sys.argv[1]))
    with ProcessPoolExecutor(2,mp_context=get_context('fork')) as pool:
        records = list(pool.map(verify,MARKETS))
    reports = pd.DataFrame([r for r,t in records])
    training = pd.concat([t for _,t in records if t is not None],ignore_index=True)
    models = pd.DataFrame(check_models(training))
    target = Path(sys.argv[2])
    target.mkdir(exist_ok=False)
    reports.to_csv(target/'markets.csv',index=False)
    models.to_csv(target/'models.csv',index=False)
    print(models.to_string(index=False))
