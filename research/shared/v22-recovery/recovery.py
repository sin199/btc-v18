"""Frozen V22 round 5. Clock T+31 after an initial one-minute reaction delay."""
from pathlib import Path
import sys
from sklearn.linear_model import LogisticRegression

HERE = Path(__file__).resolve().parent
PREV = HERE.parent/'v22-persistence'
sys.path.insert(0,str(PREV))
from model import np,pd,T,F,M,N,CUT,D,VENUES,SOURCES,net,read,tape,settlements
from score04 import save,independent

SMALL = ['side','log_dist']
FULL = SMALL+['last5','bounce','ahead','flow5','flow30','price_less_flow',
             'passed','risk','missing5','missing30']
LEVELS = ['near','middle','far','very_far']
TESTS = [('A','d60','base_end','dist_end'),('B','d60','dist_end','full_end'),
         ('C','fresh','base_new','full_new')]


def observe(frame,m,q):
    """Only completed trade bars, through and including the close at T+31."""
    i,s = frame.i.to_numpy(),frame.side.to_numpy()
    t = 5*(i+1)
    cut = t+31
    closes = m[cut[:,None]+np.arange(-61,0),3]
    opening = m[t+1,0]
    path = (closes[:,-30:]/opening[:,None]-1)*s[:,None]*10000
    vol = np.sqrt(np.square(np.diff(np.log(closes),axis=1)).sum(1)/2)*10000
    unit = np.maximum(vol,1.)
    signed = path[:,-1]
    loss = np.maximum(-signed,0.)
    dist = loss/unit
    loss_group = np.array(LEVELS)[np.digitize(dist,[.5,1.,2.])]
    last5 = (signed-path[:,-6])/unit
    flow = {}
    for width in [5,30]:
        volq,buy = q[cut[:,None]+np.arange(-width,0)].sum(1).T
        flow['flow'+str(width)] = s*(2*buy/volq-1)
        flow['missing'+str(width)] = (~np.isfinite(volq)).astype(int)
    return pd.DataFrame(dict(i=i,side=s,stamp=T+i*F+F,entry=opening,close30=closes[:,-1],
            d30=(s*(closes[:,-1]-opening)>0).astype(int),signed_bp=signed,unit_bp=unit,
            loss_bp=loss,dist=dist,log_dist=np.log1p(dist),band=np.where(signed>0,'ahead',loss_group),
            last5=last5,bounce=(signed-path.min(1))/unit,ahead=(path>0).mean(1),
            passed=frame.passed.to_numpy(int),risk=frame.risk.to_numpy(int),
            price_less_flow=last5-flow['flow5'],**flow))


def marks(a,m):
    """Not available to observe(). Rows of m are stamped with the opening minute."""
    t = (a.i.to_numpy()+1)*5
    x = a.entry.to_numpy()
    s = a.side.to_numpy()
    future = m[t[:,None]+np.arange(31,61),3]
    positive = s[:,None]*(future-x[:,None])>0
    streak = np.lib.stride_tricks.sliding_window_view(positive,5,axis=1).all(2).any(1)
    new = m[t+32,0]
    new_end = m[t+61,3]
    return pd.DataFrame(dict(close45=future[:,14],close60=future[:,29],
        d45=positive[:,14].astype(int),d60=positive[:,29].astype(int),
        ever=positive.any(1).astype(int),streak=streak.astype(int),
        first=np.where(positive.any(1),31+positive.argmax(1),np.nan),
        fresh_entry=new,fresh_close=new_end,fresh=(s*(new_end-new)>0).astype(int)))


def cohorts(k,track,m,q):
    f = read(PREV/f'inputs/{k}-{track}.csv')
    assert f.i.is_monotonic_increasing and f.i.is_unique and (f.side.abs()==1).all()
    assert f.i.between(185*D,N-13).all()
    a = observe(f,m,q)
    a = pd.concat([a,marks(a,m)],axis=1)
    a['split'] = np.select([a.i<CUT-14,a.i>=CUT],['train','test'],'purged')
    assert ((a.loc[a.split=='train','i'].max()+1)*5+66)<CUT*5
    test = a[a.split=='test'].reset_index(drop=True)
    ref = read(PREV/f'results/{k}-{track}.csv.gz')
    for col in ['i','side','d30','d45','d60','risk','passed']:
        np.testing.assert_array_equal(test[col],ref[col])
    test['regime'] = ref.regime
    test['separate'] = np.array(list(independent(test)),int)
    return a[a.split=='train'].reset_index(drop=True),test


def fit(train,test):
    tr = train[train.d30==0].reset_index(drop=True)
    te = test[test.d30==0].reset_index(drop=True)
    weights = []
    for name,target in [('end','d60'),('new','fresh')]:
        for side in [-1,1]:
            y = tr.loc[tr.side==side,target]
            te.loc[te.side==side,'base_'+name] = (y.sum()+1)/(len(y)+2)
        for model,fields in [('dist',SMALL),('full',FULL)]:
            label = model+'_'+name
            med = tr[fields].median().to_numpy()
            assert np.isfinite(med).all()
            data = tr[fields].to_numpy(float)
            x = np.where(np.isfinite(data),data,med)
            mean = x.mean(0)
            sd = x.std(0)
            sd[sd<1e-10] = 1.
            def scale(frame):
                arr = frame[fields].to_numpy(float)
                return np.clip((np.where(np.isfinite(arr),arr,med)-mean)/sd,-5,5)
            lr = LogisticRegression(C=.03,max_iter=1000,tol=1e-9)
            lr.fit(scale(tr),tr[target])
            assert lr.n_iter_[0]<1000
            te[label] = lr.predict_proba(scale(te))[:,1]
            weights.append(pd.DataFrame(dict(model=label,target=target,feature=fields,
                median=med,mean=mean,scale=sd,coef=lr.coef_[0],intercept=lr.intercept_[0],
                n_train=len(tr),n_test=len(te))))
    te['choice'] = te.side*(te.full_new>=.5)
    return tr,te,pd.concat(weights,ignore_index=True)
