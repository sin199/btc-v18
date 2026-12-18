"""All feature windows end at or before a five-minute close. No outcome arrays here."""
from market import np,pd,old,lag,D,F

LEVELS = ('Price','Flow','Impact','Lag')


def trailing(a,n):
    out = np.lib.stride_tricks.sliding_window_view(np.pad(a.ravel(),(n-5,0),constant_values=np.nan),n)[::5]
    assert len(out)==len(a)
    return out


def previous_day(a):
    # Minute observations from five-minute bars i-299 ... i-12, skipping bad minutes.
    return pd.Series(a.ravel()).rolling(1440,min_periods=1368).sum().to_numpy()[4::5]


def design(b,tape):
    cm,v,buy = tape
    t,o,h,l,c,volume = b.T
    p,q,z = {},{},{}
    r = 1e4*np.log(cm/np.column_stack([lag(c,1),cm[:,:-1]]))
    delta = 2*buy-v
    x = np.sign(delta)*np.sqrt(abs(delta))
    day = lambda a: lag(previous_day(a),12)
    slope = np.maximum(0.,day(x*r)/np.maximum(day(x*x),1e-10))
    sigma = np.sqrt(day(r*r)/day(r*0+1))
    denominator = np.maximum(sigma,.1)
    r5 = 1e4*np.log(c/lag(c,1))
    roll = old.roll
    scale = np.maximum(1,np.sqrt(5.5*(roll(r5**2,12)+roll(r5**2,D))))
    clock = 2*np.pi*((t+F)//F%D)/D
    p.update(sin=np.sin(clock),cos=np.cos(clock),weekend=((t+F)//(F*D)+3)%7>=5,
             mn_vol=np.log(denominator),rv=np.log(scale),last_move=r[:,-1]/denominator,
             last_frac=v[:,-1]/volume,relative_vol=np.log(volume/roll(volume,D)))
    for w in [1,3,12,48,D]:
        high,low = roll(h,w,'max'),roll(l,w,'min')
        move = roll(r5,w,'sum')
        p[f'move{w}'] = move/(scale*np.sqrt(w/11))
        p[f'edge{w}'] = (2*c-high-low)/np.maximum(.1,high-low)
        p[f'range{w}'] = np.log1p(1e4*np.log(high/low))
        p[f'vol{w}'] = np.log(roll(volume,w))
        p[f'eff{w}'] = abs(move)/(.1+roll(abs(r5),w,'sum'))
    z['slope'] = slope/denominator
    for n in (5,15,60):
        m,net,root,vol = [trailing(a,n) for a in (r,delta,x,v)]
        p[f'intra{n}'] = np.sqrt((m*m).mean(1))/denominator
        p[f'reverse{n}'] = m[:,:n//2].sum(1)*m[:,n//2:].sum(1)/(n*denominator**2)
        total = vol.sum(1)
        s = np.sign(root)
        q[f'cvd{n}'] = net.sum(1)/total
        q[f'intensity{n}'] = abs(net).sum(1)/total
        q[f'root{n}'] = root.sum(1)/np.sqrt(total)
        q[f'persist{n}'] = (s[:,1:]*s[:,:-1]).mean(1)
        q[f'concentrate{n}'] = (net*net).sum(1)/(total**2)
        expected = slope[:,None]*root
        gap = (abs(expected)-s*m)/denominator[:,None]
        blocked = np.maximum(gap,0)*(s!=0)
        signed = s*blocked
        z[f'stall{n}'] = signed.mean(1)
        z[f'total{n}'] = blocked.mean(1)
        z[f'burst{n}'] = (s*np.maximum(-gap,0)).mean(1)
        z[f'run{n}'] = (signed[:,1:]*signed[:,:-1]).mean(1)
        z[f'blocked_flow{n}'] = ((gap>0)*net).sum(1)/total
        z[f'pushback{n}'] = -(signed[:,:-1]*m[:,1:]).mean(1)/denominator
        z[f'late{n}'] = (signed[:,n//2:].mean(1)-signed[:,:n//2].mean(1))
    price,flow,impact = [pd.DataFrame(a) for a in [p,q,z]]
    groups = dict(Price=price,Flow=pd.concat([price,flow],axis=1),
                  Impact=pd.concat([price,flow,impact],axis=1),
                  Lag=pd.concat([price,flow.shift(1),impact.shift(1)],axis=1))
    arrays = {k:x.to_numpy(float) for k,x in groups.items()}
    valid = np.isfinite(arrays['Lag']).all(1)&np.isfinite(arrays['Impact']).all(1)
    meta = pd.DataFrame(dict(scale=scale,slope=slope,minute_sigma=sigma,cvd=q['cvd15'],stall=z['stall15'],
                          strength=z['total15'],hour=roll(r5,12,'sum'),trending=p['eff12']>.5,valid=valid))
    return arrays,meta,groups['Impact'].columns.tolist()
