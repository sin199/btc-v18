"""W06 rolling context and daily estimation. Query indices never index outcomes."""
from types import SimpleNamespace

from inputs06 import np,pd,D,T,F,old,lag

STATES = ('range','trend','high')


def features(data):
    b,buy,eligible = data
    t,o,h,l,c,v = b.T
    np.testing.assert_array_equal(t,T+np.arange(len(b))*F)
    assert np.isfinite(b).all() and (b[:,1:]>0).all()
    roll = old.roll
    r = 1e4*np.log(c/lag(c,1))
    scale = np.maximum(1,np.sqrt(5.5*(roll(r*r,12)+roll(r*r,D))))
    hour = roll(r,12,'sum')
    trend = abs(hour)>.5*(.1+roll(abs(r),12,'sum'))
    cut,peak = np.full((2,len(r)),np.nan)
    for d in range(31,(len(r)+D-1)//D):
        known = scale[(d-30)*D:d*D]
        cut[d*D:(d+1)*D] = np.quantile(known,.95)
        peak[d*D:(d+1)*D] = known.max()
    state = np.where(scale>cut,2,trend.astype(int))
    # Inputs with odd parity under sign reversal. Lag shifts the whole flow block.
    price,flows,short = [],[],[]
    for n in (1,3,12,48):
        move = roll(r,n,'sum')/(scale*np.sqrt(n/11))
        top,low = roll(h,n,'max'),roll(l,n,'min')
        width = np.maximum(.1,top-low)
        wick = (np.minimum(lag(o,n-1),c)-low)-(top-np.maximum(lag(o,n-1),c))
        price.extend([move,(2*c-top-low)/width,wick/width])
        if n<=12:
            f = roll(2*buy-v,n,'sum')/roll(v,n,'sum')
            flows.extend([f,f*np.maximum(0,1-np.sign(f)*move),f*(f*move<0)])
            short.extend([move,f])
    x = np.column_stack(price+flows)
    delay = np.column_stack(price+[lag(a,1) for a in flows])
    # Same minimum history as W05: at least 1,368 of 1,440 minutes for both clocks.
    depth = lag(roll(np.isfinite(buy).astype(float),D,'sum'),12)
    valid = (eligible & np.isfinite(x).all(1) & np.isfinite(delay).all(1) &
             (depth>=274) & (lag(depth,1)>=274) & np.isfinite(cut))
    history = np.column_stack([lag(a,1) for a in short])
    return SimpleNamespace(b=b,scale=scale,cut=cut,peak=peak,hour=hour,trend=trend,state=state,
                           valid=valid,x=x,delay=delay,history=history)


def pair(loc,peer):
    np.testing.assert_array_equal(loc.b[:,0],peer.b[:,0])
    # Only t-1 was known in the remote feed. Both controls use the same rows.
    m = loc.valid & np.r_[False,(loc.valid & peer.valid)[:-1]]
    basis = 1e4*np.log(loc.b[:,4]/peer.b[:,4])
    diffs = [lag(basis,1)-lag(basis,w+1) for w in (1,3,12)]
    own = np.column_stack([loc.x,loc.history])
    cross = np.column_stack([own,peer.history,*diffs])
    assert np.isfinite(cross[m]).all()
    return SimpleNamespace(local=loc,common=m,own=own,cross=cross)


def ridge(x,w,y,prior=0):
    a = x.T*w
    return np.linalg.solve(a@x+np.eye(x.shape[1])*(.1*len(x)+prior),a@y)


def estimate(ctx,x,tr,q,h):
    # First accepted entry is the opening one bar after the closing boundary.
    g = 1e4*(ctx.b[tr+h,4]/ctx.b[tr+2,1]-1)
    r = abs(g)/ctx.scale[tr]
    y,w = np.sign(g),np.minimum(5,r)
    rms = np.sqrt(np.mean(x[tr]**2,axis=0))
    a,v = (np.clip(x[i]/np.where(rms>0,rms,1),-5,5) for i in (tr,q))
    beta = ridge(a,w,y)
    res = y-a@beta
    pool = v@beta
    score = pool.copy()
    amp = np.full(len(q),r.mean())
    stats = dict(train=len(tr),first=tr[0],last_label=tr[-1]+h,factor=r.mean(),clipped=sum(r>5))
    for j,label in enumerate(STATES):
        train = ctx.state[tr]==j
        test = ctx.state[q]==j
        n = int(train.sum())
        adj = (r[train].sum()+288*r.mean())/(n+288)
        stats[label+'_n'] = n
        stats[label+'_factor'] = adj
        amp[test] = adj
        if n:
            score[test] += v[test]@ridge(a[train],w[train],res[train],240)
    return (np.clip(pool,-1,1),np.clip(score,-1,1),ctx.scale[q]*r.mean(),
            ctx.scale[q]*amp,stats)


def forecast(pairing,d,q,h):
    c = pairing.local
    start = d*D
    assert h in (3,12) and c.valid[q].all() and ((q>=start)&(q<start+D)).all()
    tr = np.flatnonzero(c.valid[start-30*D:start-12])+start-30*D
    assert tr[-1]+12<start
    p,s,a,b,stats = estimate(c,c.x,tr,q,h)
    out = pd.DataFrame(dict(i=q,pool_amp=a,state_amp=b,PoolMu=p*a,StateMu=s*b,
                            common=pairing.common[q]),index=q)
    if h==12:
        _,u,_,_,_ = estimate(c,c.delay,tr,q,h)
        out['LagMu'],out['ScaleMu'],out['TiltMu'] = u*b,p*b,s*a
    sample = tr[pairing.common[tr]]
    mask = pairing.common[q]
    for model,x in [('OwnLag',pairing.own),('Cross',pairing.cross)]:
        out[model+'Mu'] = out.StateMu
        if len(sample) and mask.any():
            _,u,_,amp,_ = estimate(c,x,sample,q[mask],h)
            out.loc[mask,model+'Mu'] = u*amp
    stats.update(day=d,h=h,common_n=len(sample),fallback=sum(~mask),cut=c.cut[start],peak=c.peak[start])
    assert np.isfinite(out.to_numpy(float)).all()
    return out,stats


def choose(mu,tie=0):
    long,short = [old.net(1.,1+mu/10000,s) for s in (1,-1)]
    raw = np.sign(long-short)
    forced = np.where(raw!=0,raw,tie).astype(int)
    best = np.maximum(long,short)
    return forced,np.where(best>0,forced,0),best
