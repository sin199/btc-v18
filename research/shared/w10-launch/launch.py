"""Structural eligibility at decision time and training targets with a 12-bar horizon."""
from base10 import (np,pd,read,grid,HERE,lag,roll,T,D,F,N,SEGS,indices)
from sklearn.ensemble import HistGradientBoostingClassifier

SIGN = (1,-1)
SHOCK,START,ROOM,DELAY = [v-1e-12 for v in (.01,.0025,.0075,.005)]
METHODS = ('Last','Price','Any','Cross','NoOI','WithOI')


def targets(b):
    # Training labels cannot use the evaluation cutoff on the final 12 slots:
    # a later eligible decision for the SAME endpoint may supersede an earlier one.
    c = b[:,4]
    labels = np.zeros((len(c),2,2),dtype=np.int8)
    for col,s in enumerate(SIGN):
        shocks = np.flatnonzero(s*(c[12:]/c[:-12]-1)>=SHOCK)+12
        for e in shocks[np.diff(shocks,prepend=-100)>12]:
            t = e-12
            start = next(j for j in range(t+1,e+1) if s*(c[j]/c[t]-1)>=START)
            choices = [j for j in range(t,start-2)
                       if s*(c[e]/c[j]-1)>=ROOM and s*(c[e]/b[j+2,1]-1)>=DELAY]
            if choices:
                assert choices[-1]+3<=start and choices[0]+12>=e
                labels[choices,col,1] = 1
                labels[choices[-1],col,0] = 1
    labels[-12:] = -1
    return labels


def geometry(c,s):
    """Reachable endpoints based only on the already closed part of their windows."""
    i = np.arange(len(c))
    flag = s*(c/lag(c,12)-1)>=SHOCK
    age = i-np.maximum.accumulate(np.where(flag,i,-99))
    open_slots,slacks,distances = [],[],[]
    for h in range(3,13):
        # If the future endpoint is i+h, its known anchor is i+h-12.
        anchor = lag(c,12-h)
        peak = roll(c,13-h,'max' if s==1 else 'min')
        slack = START-s*(peak/anchor-1)
        allowed = (age>12-h)&(slack>0)
        open_slots.append(allowed)
        slacks.append(np.where(allowed,slack*10000,0))
        distances.append(np.where(allowed,s*(c/anchor-1)*10000,0))
    possible = np.stack(open_slots,axis=1)
    count = possible.sum(axis=1)
    div = np.maximum(count,1)
    terms = [np.minimum(13,age),count,possible[:,:4].sum(1),np.sum(slacks,axis=0)/div,
             np.sum(distances,axis=0)/div,possible@np.arange(3,13)/div]
    return count>0,terms


def exposure(k,b):
    """Only used in matched main-period ablations. Never carry a missing point forward."""
    z = read(HERE.parent/'w02-liquidity/inputs/oi.csv')
    np.testing.assert_array_equal(z.ts_ms,T+np.arange(183*D,N,48)*F)
    ticks = z.ts_ms.to_numpy()+(1 if k=='bn' else 49)*F
    v = z[k+'_btc'].to_numpy()
    if k=='okx':
        v = np.where(z.okx_ok,v,np.nan)
    close = b[:,0]+F
    ix = np.searchsorted(ticks,close,side='right')-1
    take = np.maximum(ix,0)
    valid = (ix>=0)&(close<ticks[take]+48*F)
    assert (ticks[take[valid]]<=close[valid]).all()
    level = np.log(np.where(valid,v[take],np.nan))
    return [level-lag(level,n) for n in (48,D)]


def blocks(k,data):
    b,buy = data[k]
    other,obuy = data['okx' if k=='bn' else 'bn']
    np.testing.assert_array_equal(b[:,0],other[:,0])
    t,o,h,l,c,v,q,idx,mark = b.T
    r = 1e4*np.log(c/lag(c))
    rms = {n:np.sqrt(roll(r*r,n)+.01) for n in (3,12,48,D)}
    phase = ((t+F)%86400000)*2*np.pi/86400000
    scale = rms[12]
    general = [np.sin(phase),np.cos(phase),((t//86400000+3)%7>=5)*1.,
               np.log(rms[D]),np.log(scale),np.log(rms[3]/rms[48]),
               np.log(scale/rms[D]),np.log(v/lag(roll(v,12))),
               np.log(roll(v,12)/lag(roll(v,D))),np.log(roll(h/l-1,3)/roll(h/l-1,48))]
    signed = [1e4*np.log(c/idx),1e4*np.log(c/mark)]
    active,peer = [],[lag(1e4*np.log(c/other[:,4]))]
    for n in (1,3,12,48):
        high,low = roll(h,n,'max'),roll(l,n,'min')
        top,bot = lag(high),lag(low)
        width = np.maximum(.1,high-low)
        move = roll(r,n,'sum')/(scale*np.sqrt(n))
        wick = np.minimum(lag(o,n-1),c)-low-(high-np.maximum(lag(o,n-1),c))
        sweep = (np.maximum(0,bot-l)*(c>=bot)-np.maximum(0,h-top)*(c<=top))/width
        signed.extend([move,(2*c-high-low)/width,wick/width,sweep])
        if n>1:
            general.append(1e4*np.log(high/low))
        if n<=12:
            delta = roll(2*buy-v,n,'sum')/roll(v,n,'sum')
            active.extend([lag(delta),lag(delta/(1+abs(move))),lag(delta*(delta*move<0))])
            od = roll(2*obuy-other[:,5],n,'sum')/roll(other[:,5],n,'sum')
            om = 1e4*np.log(other[:,4]/lag(other[:,4],n))/(scale*np.sqrt(n))
            peer.extend([lag(delta-od),lag(move-om)])
    oi = exposure(k,b)
    ready = []
    groups = dict(price=[],flow=[],cross=[],oi=[])
    for s in SIGN:
        ok,geo = geometry(c,s)
        ready.append(ok)
        groups['price'].append(np.column_stack(general+geo+[s*x for x in signed]))
        groups['flow'].append(np.column_stack([s*x for x in active]))
        groups['cross'].append(np.column_stack([s*x for x in peer]))
        groups['oi'].append(np.column_stack(oi+[s*z*r for z in oi]))
    return np.stack(ready,axis=1),{n:np.stack(a,axis=1) for n,a in groups.items()}


def inputs(name,groups):
    parts = ['price']
    if name!='Price':
        parts.append('flow')
    if name=='Cross':
        parts.append('cross')
    if name=='WithOI':
        parts.append('oi')
    x = np.concatenate([groups[n] for n in parts],axis=2)
    valid = np.isfinite(x).all(axis=(1,2))
    if name=='NoOI':
        valid &= np.isfinite(groups['oi']).all(axis=(1,2))
    return x,valid


def fit_fold(x,valid,ready,y,d,name,budget):
    tr,cal,te = indices(d)
    if name in ('WithOI','NoOI'):
        assert d in (275,305,335)
    usable = ready&valid[:,None]
    use = usable[tr]
    z = y[tr,:,int(name=='Any')][use]
    assert z.min()==0 and z.max()==1
    reg = HistGradientBoostingClassifier(max_iter=40,learning_rate=.06,max_leaf_nodes=5,
                 min_samples_leaf=160,l2_regularization=4,early_stopping=False,random_state=191010)
    reg.fit(x[tr][use],z)
    ix = np.r_[cal,te]
    pred = np.zeros((len(ix),2))
    test = usable[ix]
    pred[test] = reg.predict_proba(x[ix][test])[:,1]
    score = pred.max(axis=1)
    side = np.sign(pred[:,0]-pred[:,1]).astype(int)
    n = len(cal)
    cut,selected = grid.onset.calibrate(cal,side[:n],score[:n],budget)
    record = dict(seg=d,method=name,train_sides=len(z),positive=int(z.sum()),
                 tr_start=tr[0],tr_last_target=tr[-1]+12,cal_start=cal[0],cal_last_target=cal[-1]+12,
                 test_start=te[0],cal_valid=valid[cal].sum(),test_valid=valid[te].sum(),test_n=len(te),
                 target=budget,selected=selected,cut=cut)
    out = pd.DataFrame(dict(i=te,seg=d,up=pred[n:,0],down=pred[n:,1],
                     valid=valid[te],score=score[n:],side=side[n:],cut=cut))
    assert ((out.side==0)|out.valid).all()
    return out,record


def all_scores(k,data,ref):
    b = data[k][0]
    ready,groups = blocks(k,data)
    y = targets(b)
    assert not ((y[:,:,1]==1)&~ready).any()
    frames,logs = {},[]
    base = ref.copy()
    base['score'] = np.maximum(base.up,base.down)
    base['side'] = np.sign(base.up-base.down).astype(int)
    base['valid'] = True
    frames['Clean'] = base
    for name in METHODS:
        x,valid = inputs(name,groups)
        parts = []
        for d in SEGS:
            if name in ('WithOI','NoOI') and d not in (275,305,335):
                continue
            target = int(ref.loc[ref.seg==d,'target'].unique().item())
            frame,log = fit_fold(x,valid,ready,y,d,name,target)
            parts.append(frame)
            logs.append(dict(venue=k,**log))
        frames[name] = pd.concat(parts).set_index('i')
        print(k,name,'fitted',flush=True)
    np.testing.assert_array_equal(frames['NoOI'].valid,frames['WithOI'].valid)
    return frames,logs,ready,y
