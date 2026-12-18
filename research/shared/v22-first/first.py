"""Resolved labels are used for training and scoring only. Scores never inspect a test path."""
from sklearn.linear_model import LogisticRegression
from tape import np,pd,END,LEFT,D

SCENARIOS = dict(main=(20,15,1),near=(10,15,1),far=(30,15,1),quick=(20,5,1),
                 longer=(20,30,1),instant=(20,15,0),later=(20,15,5))


def first(price,dist,minutes,wait,count=END):
    t = 5*(np.arange(count)+1)
    j = t+wait
    anchor = price[j,0] if wait else price[t-1,3]
    # BTCUSDT price ticks are 0.1. A tolerance far below one tick handles equality.
    top = anchor*(1+dist/10000)-1e-8
    low = anchor*(1-dist/10000)+1e-8
    direction = np.zeros(count,dtype='int8')  # 0 untouched, 2 order unknown
    time = np.zeros(count,dtype='int8')
    best = np.zeros(count)
    worst = np.zeros(count)
    for m in range(minutes):
        o,h,l = price[j+m,:3].T
        up,down = h>=top,l<=low
        hit = (time==0)&(up|down)
        side = np.select([o>=top,o<=low,up&down,up,down],[1,-1,2,1,-1])
        time[hit] = m+1
        direction[hit] = side[hit]
        # Exclude the entire first-touch minute from all pre-touch excursions.
        active = time==0
        best[active] = np.maximum(best[active],(h[active]/anchor[active]-1)*1e4)
        worst[active] = np.maximum(worst[active],(1-l[active]/anchor[active])*1e4)
    return direction,time,best,worst,anchor


def inputs(b,price,qty):
    # At each five-minute close, sample the trailing minute tape, including that close.
    n = len(b)
    stop = 5*np.arange(1,n+1)
    ready = stop>=60
    end = stop[ready]
    price = price[:5*n]
    o,h,l,c = price.T
    hi,lo,c5,index,mark = b[ready,2],b[ready,3],b[ready,4],b[ready,7],b[ready,8]
    np.testing.assert_array_equal(c5,c[end-1])
    log = np.log(c)
    inc = np.diff(log,prepend=log[0])
    scale = np.maximum(1e-5,np.sqrt(pd.Series(inc**2).rolling(60).mean().to_numpy()[end-1]))
    rel = lambda x,y: np.log(x/y)/scale
    p,f = {},{}
    vol,buy = qty.T
    div = np.maximum(hi-lo,.1)
    p['close_location'] = (2*c5-hi-lo)/div
    p['body'] = (c5-b[ready,1])/div
    p['index_basis'] = rel(c5,index)
    p['mark_basis'] = rel(c5,mark)
    # Sample is aligned on end-exclusive minute boundaries.
    for m in (1,5,15,60):
        px = o[end-m]
        r = rel(c5,px)/np.sqrt(m)
        p[f'return_{m}'] = r
        p[f'raw_{m}'] = np.log(c5/px)
        if m==60:
            continue
        slab = end[:,None]-np.arange(1,m+1)
        v = vol[slab].sum(1)
        q = (2*buy[slab].sum(1)-v)/v
        # All features change sign if direction and buy/sell pressure are reversed.
        f[f'imbalance_{m}'] = q
        f[f'absorption_{m}'] = q/(1+abs(r))
        f[f'pushback_{m}'] = q*np.maximum(-np.sign(q)*r,0)
        f[f'response_{m}'] = r*abs(q)
        if m==15:
            f['acceleration'] = f['imbalance_1']-q
            for a in (1,5):
                recent = vol[end[:,None]-np.arange(1,a+1)].sum(1)
                f[f'burst_{a}'] = f[f'imbalance_{a}']*np.log((recent/a)/(v/m))
    prior = end[:,None]-np.arange(6,21)
    ceiling,floor = h[prior].max(1),l[prior].min(1)
    p['sweep'] = ((lo<floor)&(c5>=floor)).astype(float)-((hi>ceiling)&(c5<=ceiling))
    p['break'] = np.maximum(0,rel(c5,ceiling))+np.minimum(0,rel(c5,floor))
    f['failed_push'] = f['imbalance_5']*np.maximum(0,-np.sign(f['imbalance_5'])*p['close_location'])
    def make(cols):
        arr = np.full((n,len(cols)),np.nan)
        arr[ready] = np.column_stack(list(cols.values()))
        return arr,list(cols)
    return {'price':make(p),'flow':make({**p,**f})}


def rolling(x,names,labels):
    ok = np.isfinite(x).all(1)
    prob = np.full(len(x),np.nan)
    folds,weights = [],[]
    for day in range(LEFT//D,END//D,30):
        first = day*D
        last = min(first+30*D,END)
        tr = np.arange(first-90*D,first-4)
        tr = tr[ok[tr]&(abs(labels[tr])==1)]
        te = np.arange(first,last)
        te = te[ok[te]]
        # Latest label uses 16 minutes after its own close, strictly before deployment.
        assert (tr[-1]+1)*5+16 < first*5
        rms = np.maximum(np.sqrt((x[tr]**2).mean(0)),1e-10)
        def scaled(ix):
            return np.clip(x[ix]/rms,-5,5)
        xx = scaled(tr)
        y = labels[tr]
        reg = LogisticRegression(fit_intercept=False,C=.001,tol=1e-9,max_iter=500,random_state=2202)
        reg.fit(np.vstack([xx,-xx]),np.r_[y,-y],sample_weight=np.full(len(y)*2,.5))
        assert reg.n_iter_[0]<500
        if len(te):
            prob[te] = reg.predict_proba(scaled(te))[:,1]
        folds.append(dict(day=day,start=first,stop=last,last_train=int(tr[-1]),train=len(tr),
                          available=len(te),unavailable=last-first-len(te)))
        weights.extend(dict(day=day,feature=name,rms=r,weight=w)
                       for name,r,w in zip(names,rms,reg.coef_[0],strict=True))
    return prob,folds,weights


def side(q,filtered=False):
    if filtered:
        return (q>=.55).astype(int)-(q<=.45).astype(int)
    return (q>.5).astype(int)-(q<.5).astype(int)


def separate(s,start,stop):
    # A fresh decision can be made only once the full T+16 window has elapsed.
    out = np.zeros_like(s)
    free = start
    for j in np.flatnonzero(s[start:stop])+start:
        if j>=free:
            out[j] = s[j]
            free = j+4
    return out
