"""Feature and action construction without future prices or realized outcome labels."""
from source13 import np,pd,F,NY,oi


def decisions(k,b,buy,lo,hi,lag):
    assert lag in (1,2)
    start = b[lo:hi,0].astype('int64')
    ny = pd.to_datetime(start+F,unit='ms',utc=True).tz_convert(NY)
    keep = (ny.weekday<5)&(ny.minute==15)&np.isin(ny.hour,[9,10])
    i = np.flatnonzero(keep)+lo
    assert (np.diff(i)>=12).all() and (len(i)%2==0)
    end = i-lag
    t = b[i,0].astype('int64')+F
    price_ix = i[:,None]-np.arange(lag+13)
    ix = end[:,None]+np.arange(-11,1)
    price_ok = (b[price_ix,5]>0).all(1)
    flow_ok = np.isfinite(buy[ix]).all(1)
    ready = price_ok&flow_ok
    r = 10000*(b[end,4]-b[end-12,4])/b[end-12,4]
    cvd = (2*buy[ix]-b[ix,5]).sum(1)
    q = b[ix,5].sum(1)
    signal = np.where(ready&(abs(r)>=14-1e-8),np.sign(r),0).astype(int)
    sign = np.where(abs(cvd)>1e-8,np.sign(cvd),0)
    selected = np.where(signal*sign<0,signal,0)
    agree = np.where(signal*sign>0,signal,0)
    reason = np.select([~price_ok,~flow_ok,signal==0,sign==0,selected!=0],
                       ['no_price','no_flow','inside_cost','neutral','divergence'],'aligned')
    published,oi_change = oi(k,t)
    frame = pd.DataFrame(dict(i=i,T_ms=t,utc=pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m-%dT%H:%MZ'),
        hour=ny[keep].hour,year=ny[keep].year,cut_ms=t-lag*F,ready=ready,ret_bp=r,cvd_btc=cvd,
        volume_btc=q,oi_ms=published,oi_change=oi_change,reason=reason,Price=signal,
        Absorb=selected,Agree=agree,Flip=-selected))
    assert (frame.Absorb.isin([-1,0,1])).all() and not ((selected!=0)&(agree!=0)).any()
    return frame


def dense(b,buy,d,lo,hi):
    def clear(bad,n,j):
        cum = np.r_[0,bad.cumsum()]
        return cum[j]-cum[j-n]==0
    ids = np.arange(lo,hi)
    ready = clear(b[:,5]<=0,14,ids+1)&clear(~np.isfinite(buy),12,ids)
    assert (ready[d.i.to_numpy()-lo]==d.ready.to_numpy()).all()
    daily = pd.DataFrame(dict(t=b[ids,0].astype('int64'),ready=ready))
    for method in ['Price','Absorb','Agree','Flip']:
        col = np.zeros(len(ids),int)
        col[d.i.to_numpy()-lo] = d[method]
        daily[method] = col
    return daily
