"""W05 rolling fits. Query rows need no realized return or event indicators."""
from market import np,pd,D,N,old,phases,StandardScaler,LogisticRegression,Ridge
from absorption import LEVELS

CLOCKS = LEVELS[:3]
FIXED = ['Neutral','Price','Flow','Impact','Lag','Reverse','FadeFlow','FadeStall']
GATES = [m+'Gate' for m in CLOCKS]
TIMED = ['Time'+m for m in CLOCKS]+['TimeNet']
METHODS = FIXED+GATES+TIMED+['Wait']


def labels(b):
    y = np.zeros((len(b),2),dtype=int)
    for e,s,first,window in old.targets(b[:,4],b[:,1],len(b)):
        y[e-12:e-1,0] = 1
        j = [i for i in window if i+2<=first]
        y[j,1] = 1
    assert (y[:,1]<=y[:,0]).all()
    return y


def available(meta,base):
    # Apply the archived decision exclusions for all uses of the primary window.
    valid = meta.valid.to_numpy(copy=True)
    i = np.arange(275*D,N-12)
    valid[i] &= np.isin(i,base.index)
    return valid


def fold(b,X,meta,valid,d,test):
    split = (d-30)*D
    tr = np.flatnonzero(valid[(d-60)*D:split-12])+(d-60)*D
    cal = np.flatnonzero(valid[split:d*D-12])+split
    assert tr[-1]+12<split<=cal[0] and cal[-1]+12<d*D<=test[0] and valid[test].all()
    ix = np.r_[cal,test]
    past = b[:split]
    y = labels(past)[tr]
    raw = (past[tr+12,4]/past[tr+2,1]-1)*1e4
    scale = meta.scale.values
    signed = np.clip(raw/scale[tr],-5,5)
    responses = np.column_stack([np.maximum(signed,0),np.maximum(-signed,0)])
    result = meta.iloc[ix].drop(columns='valid').copy()
    result['i'] = ix
    result['seg'] = d
    result['high'] = scale[ix]>np.median(scale[tr])
    info = dict(seg=d,train=len(tr),cal=len(cal),test=len(test),first_train=tr[0],
                last_label=tr[-1]+12,first_cal=cal[0],cal_last_label=cal[-1]+12,first_test=test[0],
                train_event=y[:,0].sum(),train_early=y[:,1].sum(),clip=(abs(signed)==5).sum())
    for level in LEVELS:
        matrix = X[level]
        info[level+'_cols'] = matrix.shape[1]
        norm = StandardScaler().fit(matrix[tr])
        a,q = (np.clip(norm.transform(matrix[idx]),-5,5) for idx in (tr,ix))
        model = Ridge(alpha=.1*len(a),solver='cholesky').fit(a,responses)
        up,down = (np.maximum(model.predict(q),0)*scale[ix,None]).T
        ratio = 1+(up-down)/10000
        assert (ratio>0).all()
        long,short = [old.net(1.,ratio,s) for s in (1,-1)]
        for name,val in [('Up',up),('Down',down),('Long',long),('Short',short)]:
            result[level+name] = val
        if level not in CLOCKS:
            continue
        for idx,task in enumerate(['Event','Early']):
            logit = LogisticRegression(C=.01,tol=1e-8,max_iter=1000).fit(a,y[:,idx])
            assert logit.n_iter_[0]<1000
            result[level+task] = logit.predict_proba(q)[:,1]
        cut = np.quantile(result[level+'Early'].values[:len(cal)],.98)
        result[level+'Cut'] = cut
        info[level+'Cut'] = cut
    return result.iloc[len(cal):].copy(),result.iloc[:len(cal)].copy(),info


def cooldown(i,side):
    sent = np.zeros(len(i),int)
    last = -100
    for j in np.flatnonzero(side):
        if i[j]>last+6:
            last = i[j]
            sent[j] = side[j]
    return sent


def decide(frame,base):
    i = frame.i.values
    origin = base.loc[i,'Neutral'].values.astype(int)
    frame['Neutral'] = origin
    def forced(side):
        return np.where(origin==0,0,np.where(side==0,origin,side)).astype(int)
    for name,col in [('Reverse','hour'),('FadeFlow','cvd'),('FadeStall','stall')]:
        frame[name] = forced(-np.sign(frame[col].values))
    for m in LEVELS:
        a,b = frame[m+'Long'].values,frame[m+'Short'].values
        side = np.sign(a-b).astype(int)
        frame[m] = forced(side)
        if m in CLOCKS:
            positive = np.maximum(a,b)>0
            frame[m+'Gate'] = np.where(positive,frame[m],0)
            over = (frame[m+'Early']>=frame[m+'Cut']).values
            frame['Time'+m] = cooldown(i,np.where(over,side,0))
            if m=='Impact':
                frame['TimeNet'] = cooldown(i,np.where(over&positive,side,0))
    frame['Wait'] = 0
    for m in METHODS:
        assert (np.diff(i[frame[m]!=0])>6).all()
    return frame


def issue(k,phase,b,X,meta,base):
    start,stop,days = phases(k)[phase]
    valid = available(meta,base)
    ready = np.arange(start,stop-12)
    test = ready[valid[ready]&np.isin(ready,base.index)]
    frames,calibration,folds = [],[],[]
    for d in days:
        ix = test[(test>=d*D)&(test<(d+30)*D)]
        q,c,record = fold(b,X,meta,valid,d,ix)
        frames.append(q)
        calibration.append(c)
        folds.append(dict(venue=k,phase=phase,**record))
    grid = decide(pd.concat(frames),base)
    np.testing.assert_array_equal(test,grid.index)
    return grid,pd.concat(calibration),folds
