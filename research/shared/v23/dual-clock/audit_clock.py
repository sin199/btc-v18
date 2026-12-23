"""Re-extract market features by scalar iteration, verify fit stationarity and online decisions."""
from collections import defaultdict, deque
from datetime import date
from dual import ROOT,Path,sys,json,read,oi,pd,np,ProcessPoolExecutor,check

NAMES = 'r5 r15 r60 beyond inside width prior location share minute last outside eff cluster'.split()
PERIODS = dict(main=[2024,2025],first=[2024],second=[2025],recent=[2026],extra=[1222])
TEST = [(2024,'2024-09-17',360),(2025,'2025-09-17',360),
        (2026,'2026-09-17',90),(1222,'2026-12-16',7)]
DAY = 86400000


def stamp(s):
    return (date.fromisoformat(s)-date(1970,1,1)).days


def collect(k,y):
    b,m,v,_ = oi.market(k,y)
    vol = b.volume.values
    usable = vol>0
    if y in (2024,2025,2026):
        flags = read(ROOT.parent/'onset/prices/exclusions.csv')
        usable &= ~b.t.isin(flags[flags.venue==k].t).values
    valid = np.convolve(usable.astype(int),np.ones(13,dtype=int),'valid')==13
    np.testing.assert_array_equal(v,valid)
    h,l,c = [list(map(int,col)) for col in np.rint(b[['high','low','close']].fillna(0).values.T*10000)]
    end = {2022:len(b),2023:131040}.get(y,0)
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
        if j<earliest[route] or u*(point-c[j-13])*10000<20*c[j-13]:
            continue
        earliest[route] = j+6
        side = -u if route=='R' else u
        t = int(b.t.iat[j])
        day = (t-1)//DAY
        if j<end:
            if j+12>=end or not valid[j]:
                continue
            idx = (j+1)*5+2
            label = side*(int(m[idx+14,3])-int(m[idx,0]))>0
        elif day<stamp('2024-06-14'):
            continue
        else:
            label = None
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
        entries.append([y,t,j,day,side,route,label,*q])
    return pd.DataFrame(entries,columns=['year','t','j','day','side','route','label',*NAMES])


def fit_and_score(k,a):
    heads = json.loads((ROOT/'locked/heads.json').read_text())[k]
    locked = read(ROOT/'locked/candidates.csv.gz')
    locked = locked[locked.venue==k].reset_index(drop=True)
    train = a[a.label.notna()]
    assert set(train.year)=={2022,2023}
    test = a[a.label.isna()].reset_index(drop=True)
    cols = ['t','year','j','side','route','day']
    pd.testing.assert_frame_equal(locked[cols],test[cols],check_exact=True)
    stats = []
    for (route,side),g in train.groupby(['route','side']):
        h = heads[route+str(side)]
        assert h['cols']==NAMES and h['n']==len(g) and h['hits']==sum(g.label)
        assert g.t.max()==h['last']<test.t.min()-3600000
        mu,sd = g[NAMES].mean(),g[NAMES].std(ddof=0).replace(0,1)
        np.testing.assert_allclose([mu,sd],[h['mean'],h['sd']],rtol=0,atol=1e-9)
        def design(f):
            return np.c_[np.ones(len(f)),((f[NAMES]-mu)/sd).clip(-5,5).values]
        z = design(g)
        beta = np.array([h['intercept'],*h['coef']])
        residual = z.T@(1/(1+np.exp(-z@beta))-g.label.values.astype(float))
        residual[1:] += 100*beta[1:]
        err = max(abs(residual))/len(g)
        assert err<1.e-6
        target = test[(test.route==route)&(test.side==side)]
        scores = 1/(1+np.exp(-design(target)@beta))
        diff = np.max(abs(scores-locked.score.loc[target.index]))
        assert diff<1.e-10
        stats.append(dict(venue=k,route=route,side=side,train=len(g),checks=len(scores),gradient=err,max_score_error=diff))
    return locked,stats


def replay(k,f):
    history = defaultdict(lambda:deque(maxlen=90))
    sent = defaultdict(lambda:-1800000)
    expected = defaultdict(set)
    logs = defaultdict(list)
    for r in f.itertuples():
        logs[r.day].append(r)
    start = stamp('2024-06-14')
    dates = list(range(start,start+90))+[stamp(s)+d for _,s,n in TEST for d in range(n)]
    for day in dates:
        daily,used = defaultdict(lambda:-np.inf),set()
        for r in logs[day]:
            for mode,family,rank in [('dual','all',33),(r.route,r.route,33),('balanced',r.route,18)]:
                key = (r.side,family)
                daily[key] = max(daily[key],r.score)
                if day<start+90:
                    continue
                threshold = sorted(history[key])[-rank]
                if not np.isfinite(threshold):
                    threshold = np.inf
                if mode!='balanced':
                    assert threshold==getattr(r,mode+'_cut')
                if r.score>=threshold and r.t>=sent[mode]+1800000 and (mode,r.side) not in used:
                    expected[mode].add((r.t,r.side))
                    sent[mode] = r.t
                    used.add((mode,r.side))
        for side in [1,-1]:
            for tag in ['all','C','R']:
                history[side,tag].append(daily[side,tag])
    extra = read(ROOT/'supplement/balanced.csv')
    primary = read(ROOT/'locked/alerts.csv')
    for name,q in [('R',f[f.R]),('C',f[f.C]),('dual',f[f.dual]),('dual',primary),('balanced',extra)]:
        q = q[q.venue==k]
        assert len(q)==len(expected[name]) and set(zip(q.t,q.side))==expected[name]
    return dict(venue=k,candidates=len(f),**{key:len(expected[key]) for key in ['dual','balanced','C','R']})


def audit(k):
    rows = pd.concat([collect(k,y) for y in [2022,2023,2024,2025,2026,1222]],ignore_index=True)
    f,stats = fit_and_score(k,rows)
    return stats,replay(k,f)


if __name__=='__main__':
    check('LOCK','BALANCED','CODE')
    with ProcessPoolExecutor(2) as pool:
        checks = list(pool.map(audit,['bn','okx']))
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    for name,table in [('models',[r for t,_ in checks for r in t]),('clock',[r for _,r in checks])]:
        x = pd.DataFrame(table)
        x.to_csv(out/(name+'.csv'),index=False)
        print(x.to_string(index=False))
