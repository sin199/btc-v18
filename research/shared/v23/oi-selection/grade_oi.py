"""Grade all held-out clocks, including withheld and unavailable rows."""
from select_oi import (HERE,sys,Path,read,check,np,pd,market,GZIP,
                       MIN,DAY,D,HOLDOUT,PERIODS,ProcessPoolExecutor,METHODS)

BASE = ['trend5','fade5','trend60','long','short']
COUNT = ['right','flat','missing','hit5','hit30','majority','sustained','three','both_sides',
         'first_right','first_wrong','dual','quiet',*BASE]


def book(a,b,m,v,delay):
    f = a[['venue','year','t','j','side','ready',*METHODS]].copy()
    j = a.j.values
    np.testing.assert_array_equal(a.t,b.t.values[j])
    i = 5*(j+1)+(2 if delay==89 else 1)
    p = m[i,0].astype('int64')
    complete = v[j]
    f['delay'] = delay
    f['missing'] = ~complete
    f['p'] = np.where(complete,p,0)
    ix = i[:,None]+np.arange(30)
    close = m[ix,3].astype('int64')
    side = a.side.values
    pos = np.sign(close-p[:,None])*side[:,None]
    pos[~complete,:] = 0
    f['minutes'] = (pos>0).sum(axis=1)
    f['right'] = pos[:,14]>0
    f['flat'] = complete&(pos[:,14]==0)
    f['hit5'] = pos[:,4]>0
    f['hit30'] = pos[:,29]>0
    f['majority'] = f.minutes>=16
    f['sustained'] = f.majority&f.right
    f['three'] = f.right&f.hit5&f.hit30
    f['both_sides'] = (pos.max(1)>0)&(pos.min(1)<0)
    up = (m[ix,1].astype('int64')-p[:,None])*500>=p[:,None]
    dn = (p[:,None]-m[ix,2].astype('int64'))*500>=p[:,None]
    u = np.where(up.any(1),up.argmax(1),30)
    d = np.where(dn.any(1),dn.argmax(1),30)
    first = np.sign(d-u)*side
    f['first_right'] = complete&(first==1)
    f['first_wrong'] = complete&(first==-1)
    f['dual'] = complete&(u==d)&(u<30)
    f['quiet'] = complete&(u==30)&(d==30)
    assert f[['first_right','first_wrong','dual','quiet','missing']].sum(1).eq(1).all()
    actual = side*pos[:,14]
    close5 = b.close.values[j]
    for name,n in [('trend5',0),('trend60',11)]:
        ref = np.where(close5>=b.open.values[j-n],1,-1)
        f[name] = actual==ref
        if n==0:
            f['fade5'] = actual==-ref
    f['long'],f['short'] = actual==1,actual==-1
    return f


def score(pair):
    k,y = pair
    q = read(HERE/'locked/calls.csv.gz')
    a = q[(q.venue==k)&(q.year==y)]
    b,m,v,_ = market(k,y)
    return pd.concat([book(a,b,m,v,d) for d in (89,15)],ignore_index=True)


def groups(a):
    for s in [0,1,-1]:
        f = a if not s else a[a.side==s]
        yield s,f


def equivalent(f,mode):
    # Match each venue, forecast side and 90-day period. Zero allocation is allowed.
    g = f[f.ready]
    blocks = [g.year,(g.j//D-275)//90,g.side]
    return g,g[mode].groupby(blocks).transform('mean')


def summarize(f,mode):
    if mode=='raw':
        x = f
    elif mode=='ready':
        x = f[f.ready]
    else:
        x = f[f[mode]]
    keep = f.index.isin(x.index)
    dropped = f[~keep]
    row = dict(model=mode,n=len(x),**{name:int(x[name].sum()) for name in COUNT},
               accuracy=x.right.mean(),mean_minutes=x.minutes[~x.missing].mean(),
               coverage=len(x)/len(f) if len(f) else np.nan,
               raw=len(f),lost_right=sum(dropped.right),lost_sustained=sum(dropped.sustained),
               removed_not_right=sum(~dropped.right),withheld_accuracy=dropped.right.mean())
    if mode in METHODS:
        g,w = equivalent(f,mode)
        assert np.isclose(w.sum(),len(x))
        row.update(matched_right=(w*g.right).sum(),matched_accuracy=(w*g.right).sum()/len(x) if len(x) else np.nan,
                   ready_withheld_accuracy=g.right[~g[mode]].mean(),
                   same_price=sum(x.price),changed_correct=sum(x.right&~x.price))
    return row


def bootstrap():
    cal = read(HERE.parent/'reversal/results/calendar.csv')
    a = cal[cal.year.isin([2024,2025])]
    start = int(a.begin.min())
    size = int(np.ceil((a.end.max()-start)/(DAY*7)))
    draws = np.random.default_rng(2379).integers(size,size=(10000,size))
    return start,np.stack([np.bincount(z,minlength=size) for z in draws])


def paired(f,start,draws):
    a,w = equivalent(f,'full')
    idx = (a.t.values-1-start)//(DAY*7)
    assert (idx>=0).all() and (idx<draws.shape[1]).all()
    matrix = []
    keys = ['full','price','matched',*BASE]
    for key in keys:
        wt = a[key] if key in ['full','price'] else w if key=='matched' else a.full
        correct = a[key] if key in BASE else a.right
        matrix.extend([wt,wt*correct])
    by_week = np.zeros((draws.shape[1],len(matrix)))
    np.add.at(by_week,idx,np.column_stack(matrix))
    totals = draws@by_week
    def rates(z):
        d,n = z[...,::2],z[...,1::2]
        return np.divide(n,d,out=np.full_like(d,np.nan),where=d>0)
    observed = rates(by_week.sum(0))
    ratios = rates(totals)
    def band(z):
        good = z[np.isfinite(z)]
        return np.percentile(good,[2.5,97.5]) if len(good) else [np.nan,np.nan]
    lo,hi = band(ratios[:,0])
    result = dict(n=sum(a.full),right=sum(a.full&a.right),accuracy=observed[0],
                  weeks=sum(by_week[:,0]>0),draws=sum(totals[:,0]>0),low=lo,high=hi)
    for i,key in enumerate(keys[1:],1):
        low,high = band(ratios[:,0]-ratios[:,i])
        result.update({key:observed[i],key+'_delta':observed[0]-observed[i],
                       key+'_low':low,key+'_high':high})
    return result


def run(out):
    check('DATA','LOCK')
    with ProcessPoolExecutor(2) as pool:
        f = pd.concat(pool.map(score,[(k,y) for k in ('bn','okx') for y in HOLDOUT]),ignore_index=True)
    assert not f.duplicated(['venue','t','delay']).any()
    blocks = bootstrap()
    tables,pairs = [],[]
    for (k,d),a in f.groupby(['venue','delay']):
        for label,years in PERIODS.items():
            for s,g in groups(a[a.year.isin(years)]):
                ids = dict(venue=k,delay=d,period=label,side=s)
                tables.extend(dict(**ids,**summarize(g,key)) for key in ['raw','ready',*METHODS])
                if label=='main' and d==89:
                    p = paired(g,*blocks)
                    passed = ((p['n']>=40 and p['accuracy']>=.70 and p['low']>.60) if s else
                              p['price_low']>0 and p['matched_low']>0)
                    pairs.append(dict(**ids,**p,passed=passed))
    assert len(pairs)==6
    out.mkdir(exist_ok=False)
    f.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    pd.DataFrame(tables).to_csv(out/'summary.csv',index=False)
    h = pd.DataFrame(pairs)
    h.to_csv(out/'paired.csv',index=False)
    verdict = 'candidate' if h.passed.all() else 'failed'
    (out/'verdict.txt').write_text(verdict+'\n')
    print(h[['venue','side','right','n','accuracy','low','high','price','matched','passed']].round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
