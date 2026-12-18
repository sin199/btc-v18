"""V20 research candidate. Query rows cannot supply outcomes or fit transforms."""
from grid import np,pd,D,roll,lag
from audit09 import universe,net

COUNT = 64


def design(b,buy,flow):
    _,o,h,l,c,v,q,idx,mark = b.T
    move = 1e4*np.log(c/lag(c))
    scale = np.sqrt(roll(move**2,12)+.01)
    day = np.sqrt(roll(move**2,D)+.01)
    z = [np.log(scale),np.log(scale/day),np.log(v/lag(roll(v,12))),
         np.log(roll(v,12)/lag(roll(v,D))),1e4*np.log(c/idx),1e4*np.log(c/mark)]
    for n in [1,3,12,48]:
        r = roll(move,n,'sum')/(scale*np.sqrt(n))
        high,low = roll(h,n,'max'),roll(l,n,'min')
        width = np.maximum(.1,high-low)
        top,bot = lag(high),lag(low)
        wick = (np.minimum(lag(o,n-1),c)-low)-(high-np.maximum(lag(o,n-1),c))
        sweep = np.maximum(0,bot-l)*(c>=bot)-np.maximum(0,h-top)*(c<=top)
        z.extend([r,(2*c-high-low)/width,wick/width,sweep/width])
        if flow and n<=12:
            imbalance = roll(2*buy-v,n,'sum')/roll(v,n,'sum')
            z.extend([lag(imbalance),lag(imbalance/(1+abs(r)))])
    return np.column_stack(z)


def outcomes(b):
    # A training label at j sees at most j+12. Even the most recent neighbor
    # is required to finish before the query bar, never at its close.
    labels = np.full((len(b),4),np.nan)
    labels[:-12,:2] = 0
    for e,s,first,slots in universe(b,0,len(b)):
        for j in slots:
            if (first-j)*300-15>=600:
                assert e<=j+12
                labels[j,int(s<0)] = 1
    for n,s in enumerate((1,-1)):
        labels[:-12,2+n] = net(b[2:-10,1],b[12:,4],s)
    return labels


def choose(x,y,i,valid):
    ready = np.arange(i-60*D,i-12)
    tr = ready[valid[ready]]
    assert ready[0]>=0 and ready[-1]+12<i
    if not valid[i] or len(tr)<COUNT:
        return None
    rms = np.maximum(1e-10,np.sqrt(np.mean(x[tr]**2,axis=0)))
    delta = np.clip(x[tr]/rms,-5,5)-np.clip(x[i]/rms,-5,5)
    distance = np.einsum('ij,ij->i',delta,delta)
    picked = []
    allowed = np.ones(60*D,bool)
    lo = ready[0]
    for j in tr[np.argsort(distance,kind='stable')]:
        if allowed[j-lo]:
            picked.append(j)
            allowed[max(0,j-lo-11):j-lo+12] = False
            if len(picked)==COUNT:
                break
    if len(picked)<COUNT:
        return None
    assert min(np.diff(sorted(picked)))>=12 and max(picked)+12<i
    prediction = y[picked].mean(axis=0)
    assert np.isfinite(prediction).all()
    return dict(train=len(tr),last_target=max(picked)+12,
                base_up=y[tr,0].mean(),base_dn=y[tr,1].mean(),
                early_up=prediction[0],early_dn=prediction[1],
                net_up=prediction[2],net_dn=prediction[3])


def predict(x,y,calls):
    valid = np.isfinite(x).all(axis=1)
    rows = []
    for i,s in calls.items():
        est = choose(x,y,i,valid)
        d = gate = trade = hold = 0
        if est:
            d = int(np.sign(est['net_up']-est['net_dn']))
            if d:
                tag = 'up' if d==1 else 'dn'
                trade = d if est['net_'+tag]>0 else 0
                gate = trade if est['early_'+tag]>est['base_'+tag] else 0
                hold = s if gate==s else 0
        rows.append(dict(i=i,original=s,ready=bool(est),V20=gate,Direction=d,NetOnly=trade,
                         Confirm=hold,**(est or {})))
    return pd.DataFrame(rows)


def models(b,buy,calls):
    labels = outcomes(b)
    frame = predict(design(b,buy,True),labels,calls)
    frame['NoFlow'] = predict(design(b,buy,False),labels,calls).V20
    return frame.set_index('i')
