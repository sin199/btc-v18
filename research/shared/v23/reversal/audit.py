"""Second implementation of the clock, labels, model checks and delivered-price settlement."""
from freeze import (np,pd,Path,sys,json,sha256,HERE,WAVE,D,STEP,H,MINUTE,CASES,RULES,START,
                    ProcessPoolExecutor,read,check,data)
from audit_timing import eq,scan
from audit_wave import partition,labels
from audit_grade import rates


def design(b,x):
    hi,lo,close,op = [np.rint(b[key].to_numpy()*1e4) for key in ['high','low','close','open']]
    vol = b.volume.values
    j = np.flatnonzero(np.isfinite(x.values).all(1))
    j = j[j>=48]
    end = close[j]
    base = close[j-12]
    direction = np.sign(end-base)
    last = j[:,None]-np.arange(3)
    quiet = (hi[last].max(1)-lo[last].min(1))*10000<25*end
    mask = quiet&(np.abs(end-base)*10000>=25*base)
    j = j[mask]
    last = last[mask]
    s = direction[mask]
    one,now = base[mask],end[mask]
    earlier = j[:,None]-np.arange(3,12)
    def pull(n):
        window = j[:,None]-np.arange(n)
        return np.where(s==1,hi[window].max(1)-now,now-lo[window].min(1))/now
    delta = np.abs(np.diff(close[j[:,None]-np.arange(13)],axis=1)).sum(1)
    top = hi[last]-np.maximum(op[last],close[last])
    lower = np.minimum(op[last],close[last])-lo[last]
    f = np.c_[abs(now-one)/one, s*(now-close[j-1])/close[j-1],
              s*(now-close[j-3])/close[j-3],s*(one-close[j-48])/close[j-48],pull(12),pull(48),
              (hi[last].max(1)-lo[last].min(1))/now,
              (hi[earlier].max(1)-lo[earlier].min(1))/one,abs(now-one)/delta,
              3*vol[last].sum(1)/vol[earlier].sum(1),s*(top-lower).sum(1)/now]
    values = np.zeros((len(b),11))
    values[j] = f
    side = np.zeros(len(b),int)
    side[j] = -s
    return values,side


def touch_table(m,v):
    j = np.flatnonzero(v)
    _,pos,first,last,_ = scan(m,j,0,89)
    same = (first!=0)&(first==last)
    ids = j[same]
    return pd.DataFrame(dict(j=ids,side=first[same],touch=(ids+1)*STEP+pos[same]*MINUTE,
                             second=scan(m,ids,2,89)[0]))


def joint_rows(table,lo,stop):
    w = table[table.j.between(lo,stop-H-1)]
    starts = {j:abs(key) for key,ids in partition(w,30).items() for j in ids}
    head = w.j.map(starts)
    keep = (head-(w.j+1)*STEP>=689000)&(w.second==w.side)
    return w[keep].set_index('j').side


def fit_verify(h,x,train,target):
    z = x[train]
    assert h['success']==target.sum(0).tolist()
    assert h['digest']==sha256(np.c_[train,target].astype('<i4').tobytes()).hexdigest()
    if not h['active']:
        return 0.
    eq(z.mean(0),h['center'])
    eq(np.where(z.std(0)==0,1,z.std(0)),h['scale'])
    z = np.clip((z-h['center'])/h['scale'],-5,5)
    residual = []
    for name,y in zip(['expiry','joint'],target.T,strict=True):
        p = h[name]
        if 'const' in p:
            assert y.max()==y.min() and p['const']==(sum(y)+1)/(len(y)+2)
            continue
        coef = np.asarray(p['coef'])
        e = 1/(1+np.exp(-z@coef-p['bias']))-y
        err = np.max(abs(np.r_[e@z+100*coef,e.sum()]))/len(y)
        assert err<1.e-6,err
        residual.append(err)
    return max(residual,default=0.)


def evaluate(x,h):
    z = np.clip((x-h['center'])/h['scale'],-5,5)
    def compute(p):
        if 'const' in p:
            return np.full(len(z),p['const'])
        return 1/(1+np.exp(-(z@p['coef']+p['bias'])))
    u,v = compute(h['expiry']),compute(h['joint'])
    return np.c_[x[:,0],u,v,u**2*v]


def verify_clock(k,y,b,m,v,x,a):
    f,s = design(b,x)
    table = touch_table(m,v)
    clock = np.arange(len(b))
    worst = 0.
    state = {rule:set() for rule in RULES}
    prev = dict.fromkeys(RULES,-86400000)
    close = np.rint(b.close.values*10000).astype(np.int64)
    for d in range(275,len(b)//D,30):
        model = json.loads((HERE/'predictions/models'/f'{k}-{y}-{d}.json').read_text())
        lo,split,limit = (d-275)*D,(d-60)*D,d*D
        event = joint_rows(table,lo,split)
        part = a[a.day==d]
        for side in (1,-1):
            h = model[str(side)]
            all_j = np.flatnonzero(s==side)
            train = all_j[(all_j>=lo)&(all_j+12<split)]
            train = train[v[train]]
            cal = all_j[(all_j>=split)&(all_j+12<limit)]
            test = all_j[(all_j>=limit)&(all_j<limit+30*D)&(all_j+12<len(clock))]
            assert h['n']==len(train) and h['nc']==len(cal)
            assert h['active']==(len(train)>=100 and len(cal)>=50)
            ref = m[train*5+7,0].astype(np.int64)
            ahead = side*(close[train[:,None]+[6,9,12]]-ref[:,None])
            early = event.reindex(train,fill_value=0).values==side
            target = np.c_[ahead[:,2]>0,early&(ahead>0).all(1)&(ahead[:,2]*10000>14*ref)]
            worst = max(worst,fit_verify(h,f,train,target))
            rows = part[part.side==side]
            if not h['active']:
                assert not len(rows)
                continue
            ranked = np.sort(evaluate(f[cal],h),axis=0)
            cuts = [np.interp(.99*(len(cal)-1),np.arange(len(cal)),col) for col in ranked.T]
            eq(cuts,h['cuts'])
            p = evaluate(f[test],h)
            take = p>=cuts
            wanted = take.any(1)
            eq(test[wanted],rows.j)
            eq(rows.t,b.t.values[rows.j])
            eq(p[wanted],rows[[r+'_score' for r in RULES]].values)
            eq(take[wanted],rows[[r+'_raw' for r in RULES]].values)
        for row in part.itertuples():
            day = (row.t-1)//86400000
            for rule in RULES:
                status = 'none'
                if getattr(row,rule+'_raw'):
                    if row.t-prev[rule]<3600000:
                        status = 'cooldown'
                    elif day in state[rule]:
                        status = 'daily'
                    else:
                        prev[rule] = row.t
                        state[rule].add(day)
                        masked = y in (2024,2025) and any(edge*D-H<=row.j<edge*D for edge in [365,455])
                        status = 'boundary' if masked else 'sent'
                assert status==getattr(row,rule)
    return worst


def cash(k,y,b):
    if y>=2024:
        return rates(k,b)
    source = 'flow' if y<2022 else 'timing'
    records = read(HERE.parent/source/'data/funding.csv').query('venue==@k')
    marks = dict(zip(b.t,b.close))
    events = {}
    for row in records.itertuples():
        t = row.stamp if abs(row.stamp-row.time_ms)<=1000 else row.time_ms
        slot = t-t%STEP
        if slot in marks:
            events[t] = marks[slot]*row.rate
    return events


def verify_ledger(k,y,m,b,v,f,w):
    funding = cash(k,y,b)
    ids = {j:key for key,group in partition(w,30).items() for j in group}
    by_j = {row.j:row for row in w.itertuples()}
    for row in w.itertuples():
        assert ids[row.j]==row.wave
        for lag in [15,89]:
            valid = (abs(row.wave)-row.t>=600000+lag*1000 and getattr(row,'second'+str(lag))==row.side)
            assert valid==getattr(row,'valid'+str(lag))
    j = f.j.to_numpy()
    eq(f.touch_min[f.complete],scan(m,j[v[j]],0,89)[1])
    closes = b.set_index('t').close
    for r in f.itertuples():
        assert r.complete==v[r.j] and r.wave==ids.get(r.j,0)
        for lag,offset in [(15,1),(89,2)]:
            def get(col):
                return getattr(r,col+str(lag))
            if not r.complete:
                assert np.isnan(get('gross')) and not any(get(c) for c in ['early','joint','correct','held','faded'])
                continue
            begin = r.t+offset*MINUTE
            price = m[(begin-b.t.iat[0]+STEP)//MINUTE,0]/10000.
            mark = [closes[r.t+h*MINUTE] for h in [30,45,60]]
            a,b45,end = [r.side*(p/price-1)*1e4 for p in mark]
            fund = r.side*sum(value for u,value in funding.items() if begin<u<=r.t+3600000)*1e4/price
            early = r.j in by_j and ids[r.j]*r.side>0 and getattr(by_j[r.j],'valid'+str(lag))
            held = min(a,b45,end)>0
            eq([a,b45,end,fund,*[end-fund-cost*(1+mark[-1]/price) for cost in [7,15]]],
               [get(c) for c in ['mid30','mid45','gross','funding','net','stress']])
            eq([end>0,held,max(a,b45)>0 and end<=0,early,early and held and end>14],
               [get(c) for c in ['correct','held','faded','early','joint']])


def validate(case):
    k,y = case
    def group(path):
        q = read(path)
        return q[(q.venue==k)&(q.year==y)].reset_index(drop=True)
    b,m,v,x = data(k,y)
    a = group(HERE/'predictions/actions.csv.gz')
    f = group(HERE/'results/ledger.csv.gz')
    w = group(HERE/'results/early_windows.csv.gz' if y<2022 else WAVE/'results/members.csv.gz')
    pd.testing.assert_frame_equal(a[a[RULES].eq('sent').any(axis=1)].reset_index(drop=True),f[a.columns])
    error = verify_clock(k,y,b,m,v,x,a)
    labels(b,m,v,x,w)
    verify_ledger(k,y,m,b,v,f,w)
    print(k,y,len(f),len(w),error,flush=True)
    return dict(venue=k,year=y,alerts=len(f),members=len(w),unpriced=int(sum(~f.complete)),gradient=error)


if __name__=='__main__':
    check('ACTIONS','RESULTS')
    with ProcessPoolExecutor(2) as pool:
        pd.DataFrame(list(pool.map(validate,CASES))).to_csv(Path(sys.argv[1]),index=False)
