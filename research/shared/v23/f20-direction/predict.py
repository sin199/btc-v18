"""Train for the original side with the old and expanded feature sets; keep event times fixed."""
from clocks import ROOT,Path,sys,read,pd,np,json,verify,oi,bn,MIN,GZIP
from sklearn.linear_model import LogisticRegression
from scipy.special import expit

NEW = 'extent end_position fraction consecutive impulse last'.split()


def add_index(q,data):
    np.testing.assert_array_equal(q.t,data['t'])
    valid = data['valid']
    h,l,c = (data[k][valid].astype('float64') for k in ['high','low','close'])
    upper,lower = h[:,:60].max(1),l[:,:60].min(1)
    base = c[:,59]
    scale = np.maximum(upper-lower,base/10000)
    u = -q.side.values[valid]
    edge = np.where(u>0,upper,lower)
    far = np.where(u>0,h[:,60:].max(1),l[:,60:].min(1))
    out = u[:,None]*(c[:,60:]-edge[:,None])>0
    x = q.copy()
    x['index_ok'] = valid
    features = [u*(far-edge)/scale,u*(c[:,-1]-edge)/scale,out.mean(1),
                out[:,-2:].all(1).astype(float),u*(c[:,-1]-base)*1e4/base,
                u*(c[:,-1]-c[:,-2])*1e4/c[:,-2]]
    for k,v in zip(NEW,features):
        x[k] = np.nan
        x.loc[valid,k] = v
    assert np.isfinite(x.loc[valid,NEW].values).all()
    return x


def training_labels(train):
    series = []
    prior = bn('training').set_index('t')
    for y,f in train.groupby('year'):
        assert y in (2022,2023)
        b,m,v,_ = oi.market('bn',y)
        j = f.j.values
        np.testing.assert_array_equal(b.t.values[j],f.t)
        assert v[j].all()
        start = (j+1)*5+2
        label = np.sign(m[start+14,3].astype(np.int64)-m[start,0].astype(np.int64))*f.side.values
        np.testing.assert_array_equal(prior.loc[f.t,'hit'],label==1)
        series.append(f.assign(target=label))
    return pd.concat(series)


def fit(f,cols):
    a = f[cols].values
    center,scale = a.mean(0),a.std(0)
    scale[scale==0] = 1
    design = ((a-center)/scale).clip(-5,5)
    clf = LogisticRegression(C=.01,solver='lbfgs',max_iter=2000,tol=1.e-11).fit(design,f.target==1)
    assert clf.n_iter_[0]<2000 and len(f)>150
    return dict(center=center.tolist(),scale=scale.tolist(),cols=cols,
                beta=[clf.intercept_.item(),*clf.coef_[0].tolist()],
                n=len(f),latest_label=int(f.t.max()+17*MIN))


def run(out):
    verify('LOCK','INDEX')
    q = read(ROOT/'locked/events.csv.gz')
    a = add_index(q,np.load(ROOT/'data/index.npz'))
    train = training_labels(a[a.period=='train'])
    t = train[train.index_ok&train.target.ne(0)]
    test = a[a.period!='train'].copy()
    assert t.t.max()+60*MIN<test.t.min()
    heads = {}
    for name,cols in [('price',oi.PRICE),('index',oi.PRICE+NEW)]:
        key = name+'_p'
        test[key] = np.nan
        for side in (1,-1):
            h = fit(t[t.side==side],cols)
            heads[name+str(side)] = h
            keep = test.index_ok&(test.side==side)
            z = ((test.loc[keep,cols].values-h['center'])/h['scale']).clip(-5,5)
            test.loc[keep,key] = expit(z@h['beta'][1:]+h['beta'][0])
        test[name] = np.where(test[key]<.5,-test.side,test.side)
    test['hold'] = np.where(test.consecutive==1,-test.side,test.side)
    test['original'] = test.side
    test['continue_all'] = -test.side
    assert test.t.is_unique and test[['price','index','hold']].isin([-1,1]).all().all()
    out.mkdir(exist_ok=False)
    (out/'weights.json').write_text(json.dumps(heads,sort_keys=True,allow_nan=False)+'\n')
    train.to_csv(out/'fit.csv.gz',index=False,compression=GZIP)
    test.to_csv(out/'decisions.csv',index=False)
    stats = []
    for clock in ('price20','f20'):
        for period,g in test[test[clock]].groupby('period'):
            stats.append(dict(clock=clock,period=period,n=len(g),fallback=sum(~g.index_ok),
                              **{name:sum(g[name]!=g.side) for name in ['price','index','hold']}))
    freq = pd.DataFrame(stats)
    freq.to_csv(out/'switches.csv',index=False)
    print('train',len(train),'usable',len(t),'flat',sum(train.target==0))
    print(freq.to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
