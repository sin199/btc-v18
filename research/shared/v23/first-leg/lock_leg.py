"""Fit direct long/short heads, serialize trees, freeze chronological emissions."""
from hashlib import sha256
from sklearn.ensemble import HistGradientBoostingClassifier
from leg import (ROOT,Path,sys,pd,np,verify,D,DAY,MIN,market,samples,design,first,
                 json,ProcessPoolExecutor,HOLDOUT,GZIP)


def export(h):
    def tree(t):
        assert not t.nodes['is_categorical'].any()
        return [[int(n['feature_idx']),float(n['num_threshold']),int(n['left']),int(n['right']),
                 float(n['value']) if n['is_leaf'] else None] for n in t.nodes]
    assert len(h._predictors)==80
    return dict(base=h._baseline_prediction.item(),trees=[tree(a[0]) for a in h._predictors])


def fit(k):
    features,labels,log = [],[],[]
    for year in (2022,2023):
        b,m,v,_ = market(k,year)
        j = samples(b,v)
        split = len(b) if year==2022 else 455*D
        train = j[(j+12<split)&v[j]]
        x = design(b,m,train)
        y = first(m,train,2,20)[1]
        features.append(x)
        labels.append(y)
        log.append(dict(venue=k,year=year,n=len(y),up=sum(y==1),down=sum(y==-1),both=sum(y==2),
                        flat=sum(y==0),first=int(b.t.iat[train[0]]),mature=int(b.t.iat[train[-1]])+60*MIN))
    cal = j[j>=split]
    z = design(b,m,cal)
    assert max(r['mature'] for r in log)<b.t.iat[cal[0]]
    model = {}
    for side in (1,-1):
        h = HistGradientBoostingClassifier(max_iter=80,learning_rate=.06,max_leaf_nodes=7,
                min_samples_leaf=300,l2_regularization=10,early_stopping=False,random_state=2378)
        model[side] = h.fit(np.vstack(features),np.concatenate(labels)==side)
    p = predict(model,z)
    cut = {s:float(np.quantile(p.score[p.side==s],.997,method='higher')) for s in (1,-1)}
    cal_rows = [dict(venue=k,side=s,count=sum(p.side==s),threshold=cut[s],
                     first=int(b.t.iat[cal[0]]),last=int(b.t.iat[cal[-1]])) for s in (1,-1)]
    return model,cut,log,cal_rows,digest(k,2023,p,b,cal)


def predict(model,x):
    up,dn = [model[s].predict_proba(x)[:,1] for s in (1,-1)]
    return pd.DataFrame(dict(up=up,down=dn,side=np.sign(up-dn).astype(int),
                             score=np.maximum(up,dn)*abs(up-dn)))


def digest(k,y,p,b,j):
    a = np.c_[b.t.values[j],p.up,p.down].astype('<f8')
    return dict(venue=k,year=y,rows=len(j),sha256=sha256(a.tobytes()).hexdigest())


def route(t,side,scores,cut):
    thresholds = np.where(side==1,cut[1],cut[-1])
    qualified = (side!=0)&(scores>=thresholds)
    last = -DAY
    accepted = []
    for i in np.flatnonzero(qualified):
        if (t[i]-1)//DAY>(last-1)//DAY and t[i]-last>=60*MIN:
            last = t[i]
            accepted.append(i)
    return accepted,qualified


def forecast(k):
    h,cut,train,cals,cal_hash = fit(k)
    trees = {str(s):export(a) for s,a in h.items()}
    clocks,digests,counts = [],[cal_hash],[]
    for year in HOLDOUT:
        b,m,v,_ = market(k,year)
        j = samples(b,v)
        assert b.t.iat[j[0]]>cals[0]['last']
        x = design(b,m,j)
        p = predict(h,x)
        digests.append(digest(k,year,p,b,j))
        stamp = b.t.values[j]
        take,passed = route(stamp,p.side.values,p.score.values,cut)
        row = p.assign(venue=k,year=year,t=stamp,j=j,cutoff=p.side.map(cut)).iloc[take]
        clocks.append(row)
        counts.append(dict(venue=k,year=year,ready=len(j),passed=int(sum(passed)),sent=len(row),
                           long=sum(row.side==1),short=sum(row.side==-1)))
    return trees,train,cals,digests,counts,pd.concat(clocks,ignore_index=True)


def run(out):
    verify()
    with ProcessPoolExecutor(2) as pool:
        a = list(pool.map(forecast,['bn','okx']))
    out.mkdir(exist_ok=False)
    for i,name in enumerate(['training','thresholds','digests','counts'],1):
        pd.DataFrame(a[0][i]+a[1][i]).to_csv(out/(name+'.csv'),index=False)
    for k,result in zip(('bn','okx'),a):
        (out/(k+'.json')).write_text(json.dumps(result[0],separators=(',',':'),allow_nan=False)+'\n')
    f = pd.concat([r[-1] for r in a],ignore_index=True)
    assert not f.duplicated(['venue','t']).any()
    f.to_csv(out/'calls.csv.gz',index=False,compression=GZIP)
    print((out/'counts.csv').read_text())


if __name__=='__main__':
    run(Path(sys.argv[1]))
