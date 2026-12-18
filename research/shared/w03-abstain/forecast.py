"""W03 causal filtering and side choice. Labels never enter the feature matrix."""
from baseline import np,pd,old,D,F,PERIODS
from sklearn.ensemble import HistGradientBoostingClassifier,HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

FILTERS = ['Strength','Vol','Event','Room','Race','Joint']
METHODS = ['Neutral',*FILTERS,'Side','EventSide','Value']
PARAMS = dict(max_iter=60,learning_rate=.05,max_leaf_nodes=7,min_samples_leaf=120,
              l2_regularization=10.,early_stopping=False,random_state=190303)


def lag(x,n):
    return pd.Series(x).shift(n).to_numpy()


def features(b):
    ts,o,h,l,c,v = b.T
    ret = np.r_[np.nan,1e4*np.diff(np.log(c))]
    roll = old.roll
    x = {}
    for w in (3,12,48,D):
        high,low = roll(h,w,'max'),roll(l,w,'min')
        move = 1e4*np.log(c/lag(c,w))
        x[f'rv{w}'] = np.sqrt(roll(ret**2,w))
        x[f'range{w}'] = 1e4*np.log(high/low)
        x[f'volume{w}'] = np.log(roll(v,w))
        x[f'move{w}'] = move
        x[f'eff{w}'] = abs(move)/(roll(abs(ret),w,'sum')+.1)
        x[f'edge{w}'] = (c-low)/np.maximum(.1,high-low)
        if w in (12,48):
            for s,z,ext,name in [(1,h,high,'upper'),(-1,l,low,'lower')]:
                level = lag(ext,1)
                x[f'{name}_break{w}'] = np.maximum(s*(c-level),0)*1e4/c
                x[f'{name}_fail{w}'] = (s*(c-level)<=0)*np.maximum(s*(z-level),0)*1e4/c
    x['body'] = 1e4*np.log(c/o)
    x['rvol'] = np.log(v/roll(v,D))
    phase = 2*np.pi*((ts+F)//F%D)/D
    x['clock_sin'],x['clock_cos'] = np.sin(phase),np.cos(phase)
    x['weekend'] = ((ts+F)//(D*F)+3)%7>=5
    hour = 1e4*(c/lag(c,12)-1)
    for s,name in [(1,'up'),(-1,'dn')]:
        hit = (s*hour>=100-1e-8).astype(float)
        x[f'{name}_count'] = roll(hit,12,'sum')
        x[f'{name}_gap'] = 100-s*hour
    # Future endpoints i+j will be compared with i+j-12, always known at i.
    for j in range(2,13):
        x[f'anchor{j}'] = 1e4*(c/lag(c,12-j)-1)
    frame = pd.DataFrame(x)
    assert np.isfinite(frame.iloc[D:].to_numpy(float)).all()
    return frame


def outcomes(b,i):
    """Outcomes evaluated on closed bars only. Call with a purged prefix for fitting."""
    c = b[:,4]
    assert (i>=24).all() and (i+12<len(c)).all()
    ep = np.zeros(len(c),bool)
    for e,*_ in old.targets(c,b[:,1],len(c)):
        ep[e] = True
    step = i[:,None]+np.arange(2,13)
    entry = b[i+2,1]
    path = (c[step]/entry[:,None]-1)*1e4
    result = dict(event=ep[step].any(1),room=(abs(path)>=50-1e-8).any(1))
    for s,key in [(1,'L'),(-1,'S')]:
        delta = s*path
        good = np.where(delta>=50-1e-8,np.arange(11),99).min(1)
        bad = np.where(delta<=-25+1e-8,np.arange(11),99).min(1)
        result['race'+key] = good<bad
        result['risk'+key] = bad<99
        result['favorable'+key] = np.maximum(0,delta.max(1))
        result['adverse'+key] = np.maximum(0,(-delta).max(1))
        value = old.net(entry,c[i+12],s)
        result['win'+key] = value>0
        result['net'+key] = value
    return pd.DataFrame(result)


def forecast(b,x,d,queries):
    start,stop = (d-90)*D,(d-30)*D
    tr = np.arange(start,stop-12)
    assert tr[-1]+12<stop<=queries.min()
    y = outcomes(b[:stop],tr)
    # Remove the identically zero anchor for j=12.
    design = x.drop(columns='anchor12').to_numpy(float)
    vol = x[['rv12','rv288']].to_numpy()
    normalize = StandardScaler().fit(vol[tr])
    fit = LogisticRegression(C=.1,max_iter=1000,tol=1e-9)
    fit.fit(normalize.transform(vol[tr]),y.event)
    pred = {'p_vol':fit.predict_proba(normalize.transform(vol[queries]))[:,1]}
    for key in ['event','room','raceL','raceS','riskL','riskS','winL','winS','netL','netS']:
        if key.startswith('net'):
            reg = HistGradientBoostingRegressor(**PARAMS)
            reg.fit(design[tr],y[key].clip(-300,300))
            pred['mu_'+key] = reg.predict(design[queries])
        else:
            assert y[key].nunique()==2
            clf = HistGradientBoostingClassifier(**PARAMS)
            clf.fit(design[tr],y[key])
            pred['p_'+key] = clf.predict_proba(design[queries])[:,1]
    return pd.DataFrame(pred),dict(start=start,train=len(tr),last_label=tr[-1]+12,
                                    train_event_rate=y.event.mean(),train_room_rate=y.room.mean())


def decide(q):
    """Frozen gates. The calibration rows are prior Neutral alerts after cooldown."""
    s = q.Neutral.to_numpy()
    orient = lambda name:np.where(s>0,q[name+'L'],q[name+'S'])
    race = orient('p_race')
    scores = dict(Strength=q.score,Vol=q.p_vol,Event=q.p_event,Room=q.p_room,Race=race,
                  Joint=q.p_event*race*(1-orient('p_risk')))
    cuts = {}
    for m,value in scores.items():
        cut = np.quantile(np.asarray(value)[q.cal],.20) if q.cal.any() else np.nan
        cuts[m+'_cut'] = cut
        q[m+'_score'] = value
        q[m] = np.where(value>=cut,s,0)
    q['Side'] = np.sign(q.p_winL-q.p_winS).astype(int)
    q['EventSide'] = np.where(q.Event!=0,q.Side,0)
    chosen = np.where(q.Side>0,q.mu_netL,q.mu_netS)
    q['Value'] = np.where(chosen>0,q.EventSide,0)
    return q,cuts


def issue(k,b,x,base,phase):
    start,end,days = PERIODS[phase]
    periods,records,signals = [],[],[]
    for d in days:
        z = base[(base.seg==d)&(base.Neutral!=0)].reset_index(drop=True)
        pred,meta = forecast(b,x,d,z.i.to_numpy())
        q,cuts = decide(pd.concat([z,pred],axis=1))
        q['warm'] = (~q.cal)&(q.i<start*D)
        records.append(q.assign(venue=k,phase=phase))
        assert q.loc[q.cal,'i'].empty or q.loc[q.cal,'i'].max()+12<d*D
        g = base[(base.seg==d)&(~base.cal)&(base.i>=D*start)].set_index('i').copy()
        assert g.index.max()+12<end*D
        q = q[~q.cal&~q.warm].set_index('i')
        g[METHODS[1:]] = q[METHODS[1:]].reindex(g.index,fill_value=0).astype(int)
        for m in METHODS:
            assert ((g.Neutral!=0)|(g[m]==0)).all()
        tr = np.arange(meta['start'],meta['last_label']-11)
        sig = np.sqrt((x.rv12**2+x.rv288**2)*.5)
        g['high'] = sig.iloc[g.index].values>np.median(sig.iloc[tr])
        g['trending'] = x.eff12.iloc[g.index].values>.5
        signals.append(g.reset_index())
        periods.append(dict(venue=k,phase=phase,seg=d,**meta,cal_start=(d-30)*D,
              cal_last_label=d*D-1,first_action=g.index.min(),last_action=g.index.max(),
              valid=len(g),cal_alerts=z.cal.sum(),test_alerts=len(q),neutral_cut=g.cut.iloc[0],**cuts))
    return pd.concat(signals,ignore_index=True),pd.concat(records,ignore_index=True),periods
