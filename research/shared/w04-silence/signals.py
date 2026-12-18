"""W04 models and online merge rule. The future is accessed only for training labels."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
W03 = HERE.parent/'w03-abstain'
A03 = HERE.parent/'a03-liquidity'
sys.path.insert(0,str(W03))
from baseline import (np,pd,D,N,T,F,old,ROOT,W01,bars,reference,neutral,PERIODS,checks)
from forecast import (features,lag,PARAMS,StandardScaler,LogisticRegression,
                      HistGradientBoostingClassifier)
import replay as prior

METHODS = ('Reserve','Any','Direct','Split')
SIDES = [(1,'L'),(-1,'S')]
SIDE_PARAMS = dict(max_iter=35,learning_rate=.05,max_leaf_nodes=5,min_samples_leaf=40,
                   l2_regularization=10.,early_stopping=False,random_state=190404)


def inputs_check():
    checks()
    for path in (W03,A03):
        subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS'],cwd=path,check=True)


def geometry(c):
    """For endpoint i+h, the first close is i+h-12. Test only the observed prefix."""
    hour = 1e4*(c/lag(c,12)-1)
    out = {}
    for side,key in SIDES:
        hit = (hour*side>=100-1e-8).astype(int)
        count = np.zeros(len(c),int)
        best = np.full(len(c),np.inf)
        buffer = np.zeros(len(c))
        for h in range(2,13):
            anchor = lag(c,12-h)
            adverse = old.roll(c*side,13-h,'max')*side
            gap = 25-side*(adverse/anchor-1)*1e4
            ok = (old.roll(hit,13-h,'max')==0)&(gap>1e-8)
            need = side*(anchor*(1+side*.01)/c-1)*1e4
            count += ok
            buffer = np.maximum(buffer,np.where(ok,gap,0))
            best = np.minimum(best,np.where(ok,np.maximum(75.,need),np.inf))
        out['possible'+key] = count
        out['headroom'+key] = buffer
        out['required'+key] = np.where(count,best,0.)
    return pd.DataFrame(out)


def labels(b):
    """For training, b must end before the first calibration timestamp."""
    event = np.zeros(len(b),bool)
    ans = np.zeros((len(b),2),bool)
    for e,s,first,window in old.targets(b[:,4],b[:,1],len(b)):
        event[e-12:e-1] = True
        ix = [j for j in window if j+2<=first]
        ans[ix,int(s<0)] = True
    assert event[ans.any(1)].all()
    return event,ans


def matrix(b):
    return features(b).drop(columns='anchor12'),geometry(b[:,4])


def prob(x,tr,ix,y,params):
    assert np.unique(y[tr]).size==2
    return HistGradientBoostingClassifier(**params).fit(x[tr],y[tr]).predict_proba(x[ix])[:,1]


def fold(b,mat,d,base):
    start,stop = (d-90)*D,(d-30)*D
    tr = np.arange(start,stop-12)
    event,early = labels(b[:stop])
    conditional = tr[event[tr]]
    part = base[base.seg==d].copy().reset_index(drop=True)
    i = part.i.to_numpy()
    assert tr[-1]+12<stop<=i.min() and i[part.cal].max()+12<d*D
    frame,geo = mat
    x = frame.to_numpy(float)
    full = np.column_stack([x,geo])
    vol = frame[['rv12','rv288']].to_numpy()
    scale = StandardScaler().fit(vol[tr])
    logit = LogisticRegression(C=.1,tol=1e-9,max_iter=1000).fit(scale.transform(vol[tr]),event[tr])
    part['Vol'] = logit.predict_proba(scale.transform(vol[i]))[:,1]
    part['VolTree'] = prob(vol,tr,i,event,PARAMS)
    part['Event'] = prob(x,tr,i,event,PARAMS)
    level = np.sqrt((vol**2).mean(1))
    part['high'] = level[i]>np.median(level[tr])
    part['trending'] = frame.eff12.to_numpy()[i]>.5
    for j,(s,key) in enumerate(SIDES):
        allowed = geo['possible'+key].values>0
        assert allowed[tr[early[tr,j]]].all()
        part['possible'+key] = geo['possible'+key].values[i]
        part['Cond'+key] = prob(full,conditional,i,early[:,j],SIDE_PARAMS)
        part['Split'+key] = part.Event*part['Cond'+key]*allowed[i]
        part['Direct'+key] = prob(full,tr,i,early[:,j],SIDE_PARAMS)*allowed[i]
    for m in METHODS:
        if m in ('Reserve','Any'):
            part[m+'_score'] = part.score if m=='Reserve' else part.Event
            part[m+'_side'] = part.choice
        else:
            long,short = part[m+'L'],part[m+'S']
            part[m+'_side'] = np.sign(long-short).astype(int)
            part[m+'_score'] = np.maximum(long,short)
    return part,dict(seg=d,train=len(tr),conditional=len(conditional),positiveL=early[tr,0].sum(),
                     positiveS=early[tr,1].sum(),last_label=tr[-1]+12,first_cal=i[0],
                     cal_last_label=i[part.cal].max()+12,first_test=i[~part.cal].min())


def silent(df):
    i = df.i.values
    last = np.maximum.accumulate(np.where(df.Neutral!=0,i,-100))
    return i>last+6


def merge_stream(test,m):
    """After a new alert, even a later Neutral alert has to wait for this stream's cooldown."""
    i = test.i.to_numpy()
    first = test.Neutral.to_numpy(int)
    supplement = np.where(test.silent&(test[m+'_score']>=test[m+'_cut']),test[m+'_side'],0)
    result = np.zeros(len(i),int)
    last = -100
    for j in np.flatnonzero((first!=0)|(supplement!=0)):
        if i[j]>last+6:
            last = i[j]
            result[j] = first[j] or supplement[j]
    test[m] = result
    test[m+'_add'] = np.where(first==0,result,0)
    assert (np.diff(i[result!=0])>6).all()


def issue(k,b,ref,phase,mat=None):
    if mat is None:
        mat = matrix(b)
    base = neutral(k,ref,phase)
    pieces,meta = [],[]
    for d in PERIODS[phase][2]:
        part,record = fold(b,mat,d,base)
        cal = part[part.cal]
        ready = silent(cal)
        part['silent'] = False
        part.loc[part.cal,'silent'] = ready
        record.update(venue=k,phase=phase,cal_silent=ready.sum())
        for m in METHODS:
            cut = np.quantile(cal.loc[ready,m+'_score'],.995)
            part[m+'_cut'] = cut
            record[m+'_cut'] = cut
        meta.append(record)
        pieces.append(part)
    q = pd.concat(pieces,ignore_index=True)
    test = q[~q.cal].copy()
    test['silent'] = silent(test)
    for m in METHODS:
        merge_stream(test,m)
    return test.reset_index(drop=True),q[q.cal].copy(),meta
