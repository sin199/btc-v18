"""Independent scalar candidates, gradient checks, per-day ranks and matured admission masks."""
from datetime import date
from models import ROOT,Path,sys,json,read,oi,pd,np,ProcessPoolExecutor,check
NAMES = 'r5 r15 r60 beyond inside width prior location share minute last outside eff cluster'.split()
PERIODS = dict(main=[2024,2025],first=[2024],second=[2025],recent=[2026],extra=[1222])
TEST = [(2024,'2024-09-17',360),(2025,'2025-09-17',360),
        (2026,'2026-09-17',90),(1222,'2026-12-16',7)]
DAY = 86400000


def stamp(s):
    return (date.fromisoformat(s)-date(1970,1,1)).days


def collect(k,y,available):
    b,m,v,_ = oi.market(k,y)
    vol = b.volume.values
    usable = vol>0
    if y in (2024,2025,2026):
        flags = read(ROOT.parent/'onset/prices/exclusions.csv')
        usable &= ~b.t.isin(flags[flags.venue==k].t).values
    valid = np.convolve(usable.astype(int),np.ones(13,dtype=int),'valid')==13
    np.testing.assert_array_equal(v,valid)
    h,l,c = [list(map(int,col)) for col in np.rint(b[['high','low','close']].fillna(0).values.T*10000)]

    earliest = dict(C=79200,R=79200)
    entries = []
    for j in range(79200,len(b)-12):
        if not valid[j-12] or not valid[j-13] or c[j-13]<=0 or h[j]<=l[j]:
            continue
        hi,lo = max(h[j-12:j]),min(l[j-12:j])
        if hi<=lo or lo==c[j] or hi==c[j]:
            continue
        if h[j]>hi and l[j]>=lo:
            u,point,edge,col = 1,h[j],hi,1
        elif l[j]<lo and h[j]<=hi:
            u,point,edge,col = -1,l[j],lo,2
        else:
            continue
        route = 'R' if lo<c[j]<hi else 'C'
        if route!='R' or j<earliest[route] or u*(point-c[j-13])*10000<20*c[j-13]:
            continue
        earliest[route] = j+6
        side = -u if route=='R' else u
        t = int(b.t.iat[j])
        day = (t-1)//DAY
        if not all(t-lag*300000 in available for lag in range(1,15)):
            continue
        idx = 5*j+7
        move = side*(m[idx:idx+30,3].astype('int64')-int(m[idx,0]))
        label = valid[j] and move[14]>0
        sustained = label and sum(move>0)>=16
        leg = m[5*j:5*j+5]
        path = [c[j-1]]+list(map(int,leg[:,3]))
        assert c[j]==path[-1]
        length = sum(abs(y1-y0) for y0,y1 in zip(path,path[1:]))
        q = [u*10000*(c[j]/c[j-w]-1) for w in [1,3,12]]
        q.extend(x*10000/c[j-1] for x in [abs(point-edge),u*(edge-c[j]),h[j]-l[j],hi-lo])
        q.extend([u*(1-2*(c[j]-l[j])/(h[j]-l[j])),vol[j]/sum(vol[j-11:j+1]),
                  max(i for i in range(5) if leg[i,col]==point)+1,
                  u*10000*(path[-1]/path[-2]-1),sum(u*(x-edge)>0 for x in path[1:])/5,
                  u*(path[-1]-path[0])/length if length else 0,
                  sum(abs(p-edge)<=(hi-lo)/4 for p in c[j-12:j])/12])
        entries.append([y,t,j,day,side,valid[j],label,sustained,*q])
    return pd.DataFrame(entries,columns=['year','t','j','day','side','ok','hit','sustained',*NAMES])


DAYS = [stamp(start)+i for _,start,n in [(2022,'2022-09-18',360),(2023,'2023-09-18',360),*TEST] for i in range(n)]
INDEX = {d:i for i,d in enumerate(DAYS)}
FEATURES = NAMES[10:]


def design(x,h):
    return np.c_[np.ones(len(x)),((x[h['cols']].values-h['mean'])/h['sd']).clip(-5,5)]


def qualify(h,train,mask,errors):
    columns = NAMES[:10]+[s for i,s in enumerate(FEATURES) if mask&(1<<i)]
    assert h['cols']==columns and h['n']==len(train)
    assert h['mature']==train.t.max()+3600000
    np.testing.assert_allclose(h['mean'],train[columns].mean(),atol=1e-9,rtol=0)
    np.testing.assert_allclose(h['sd'],train[columns].std(ddof=0),atol=1e-9,rtol=0)
    z = design(train,h)
    b = np.array([h['hit'],h['sustained']]).T
    grad = z.T@(1/(1+np.exp(-z@b))-train[['hit','sustained']].values.astype(float))
    grad[1:] += 100*b[1:]
    residual = abs(grad).max()/len(z)
    assert residual<1e-6
    errors.append(residual)


def forecast(x,h):
    logits = design(x,h)@np.array([h['hit'],h['sustained']]).T
    return 1/(1+np.exp(-logits))


def serial(x,s,start,end):
    """Only append today's maximum after the daily selections have finished."""
    past = []
    picks,cuts = np.zeros_like(s,bool),np.full_like(s,np.inf)
    cursor = 0
    for day in range(start-90,end):
        limit = np.full(s.shape[1],np.inf)
        if day>=start:
            limit = np.sort(np.array(past[-90:]),axis=0)[-33]
            limit[~np.isfinite(limit)] = np.inf
        today = np.full(s.shape[1],-np.inf)
        while cursor<len(x) and x.ix.iat[cursor]==day:
            picks[cursor] = (s[cursor]>=limit)&(today<limit)
            cuts[cursor] = limit
            today = np.maximum(today,s[cursor])
            cursor += 1
        past.append(today)
    assert cursor==len(x)
    return picks,cuts


def compare(v,w):
    np.testing.assert_allclose(v,w,atol=1e-10,rtol=0)


def verify(k):
    metrics = read(ROOT.parent/'oi-selection/data/metrics.csv.gz')
    stamps = set(metrics[(metrics.oi>0)&(metrics.ratio>0)].t)
    a = pd.concat([collect(k,y,stamps) for y in [2022,2023,2024,2025,2026,1222]],ignore_index=True)
    a['ix'] = a.day.map(INDEX)
    assert a.ix.notna().all() and a.t.is_unique
    models = json.loads((ROOT/'locked/models.json').read_text())[k]
    newer = json.loads((ROOT/'rolling/models.json').read_text())[k]
    locked = read(ROOT/'locked/frozen.csv.gz').query('venue==@k').set_index('t')
    roll = read(ROOT/'rolling/clocks.csv.gz').query('venue==@k').set_index('t')
    updates = read(ROOT/'locked/updates.csv').query('venue==@k').set_index(['side','ix'])
    verified,extra,errors = [],[],[]
    for side in [-1,1]:
        f = a[a.side==side]
        def hist(i,j):
            # Independent calendar cutoff, not the row's integer bar number.
            return f[(f.ix>=i)&(f.ix<j)&(f.t+3600000<=(DAYS[j-1]+1)*DAY)&f.ok]
        for name,cut,start,end in [('spring',450,540,630),('standard',540,720,len(DAYS))]:
            tr = hist(0,cut)
            x = f[f.ix.between(start-90,end-1)&(f.t+3600000<=(DAYS[end-1]+1)*DAY)].reset_index(drop=True)
            group = models[name+str(side)]
            views = []
            for mask in range(16):
                h = group[str(mask)]
                qualify(h,tr,mask,errors)
                assert h['mature']<x.t.min()
                views.append(forecast(x,h))
            scores = np.stack(views,axis=1)
            rank = scores.mean(axis=2)
            take,threshold = serial(x,rank,start,end)
            ids = np.flatnonzero(x.ix>=start)
            ref = locked.loc[x.t.iloc[ids]]
            for col in ['j','year','side','ix','day']:
                np.testing.assert_array_equal(ref[col],x[col].iloc[ids])
            np.testing.assert_array_equal(take[ids],ref[['m'+str(i) for i in range(16)]])
            compare(rank[ids,0],ref.price_score)
            compare(threshold[ids,0],ref.price_cut)
            verified.extend(ref.index)
            for begin in range(start,end,30):
                log = updates.loc[(side,begin)]
                active = np.ones(4,bool)
                for period,i in [('earlier',begin-90),('later',begin-45)]:
                    cutoff = (DAYS[i+44]+1)*DAY
                    u = x[x.ix.between(i,i+44)&(x.t+3600000<=cutoff)]
                    assert log[period+'_mature_ms']==u.t.max()+3600000<=DAYS[begin]*DAY
                    u = u[u.ok]
                    assert len(u)==log[period+'_n']
                    err = ((scores[u.index,:,0]-u.hit.values[:,None])**2).mean(0)
                    delta = err[[1,2,4,8]]-err[0]
                    compare(delta,[log[period+'_'+c] for c in FEATURES])
                    active &= (len(u)>=100)&(delta<0)
                m = int(active@[1,2,4,8])
                assert log['mask']==m
                ids = x.index[x.ix.between(begin,begin+29)]
                r = locked.loc[x.t.iloc[ids]]
                assert r['mask'].eq(m).all()
                np.testing.assert_array_equal(take[ids,m],r.gate)
                compare(rank[ids,m],r.gate_score)
                compare(threshold[ids,m],r.gate_cut)
        for begin in range(720,len(DAYS),30):
            end = min(begin+30,len(DAYS))
            tr = hist(begin-450,begin-90)
            h = newer[f'{begin}_{side}']
            qualify(h,tr,0,errors)
            x = f[f.ix.between(begin-90,end-1)].reset_index(drop=True)
            assert h['mature']<x.t.min()
            u = forecast(x,h).mean(1)
            v = forecast(x,models['standard'+str(side)]['0']).mean(1)
            z = np.column_stack([v,u,(v+u)*.5])
            take,limits = serial(x,z,begin,end)
            ids = x.index[x.ix>=begin]
            r = roll.loc[x.t.iloc[ids]]
            extra.extend(r.index)
            for j,key in enumerate(['m0','recent_fit','blend']):
                np.testing.assert_array_equal(take[ids,j],r[key])
                compare(z[ids,j],r[key+'_score'])
                compare(limits[ids,j],r[key+'_cut'])
    for folder,expected,clock,seen in [('locked',locked,'gate',verified),('rolling',roll,'blend',extra)]:
        assert sorted(seen)==list(expected.index)
        selection = expected[expected.m0|expected[clock]]
        alerts = read(ROOT/folder/'alerts.csv').query('venue==@k').set_index('t')
        pd.testing.assert_frame_equal(selection[alerts.columns],alerts,check_exact=True)
    return dict(venue=k,models=len(errors),max_gradient=max(errors),primary=len(verified),
                rolling=len(extra),updates=len(updates),alerts=locked.gate.sum(),blend=roll.blend.sum())


if __name__=='__main__':
    check('LOCK','ROLL','POLICY','ROLLING')
    with ProcessPoolExecutor(2) as pool:
        table = pd.DataFrame(pool.map(verify,['bn','okx']))
    table.to_csv(Path(sys.argv[1]),index=False)
    print(table.to_string(index=False))
