"""Rank quiet retracement candidates using strictly mature training windows."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys

from scipy.special import expit
from sklearn.linear_model import LogisticRegression

HERE = Path(__file__).resolve().parent
WAVE = HERE.parent/'wave'
sys.path.insert(0,str(WAVE))
from clocks_wave import (np,pd,read,market,gather,pinned,GROUPS,STEP,MINUTE,D,H,START)
from waves import cluster
from label import classify

CASES = GROUPS+[('bn',2020),('bn',2021)]
RULES = ['hour','expiry','joint','combined']
GZIP = dict(method='gzip',mtime=0)


def check(*stages):
    if not __debug__:
        raise RuntimeError('Use Python with assertions enabled')
    pinned('CALLS','RESULTS','AUDIT')
    gather.verify('DATA')
    for stage in ('INPUTS',*stages):
        subprocess.run(['sha256sum','--quiet','-c',stage+'.sha256'],cwd=HERE,check=True)


def data(k,y):
    if y>=2022:
        return market(k,y)
    assert k=='bn'
    b,m,v,_,x = gather.tape(k,y)
    assert len(v)==605*D-H and b.t.diff().dropna().eq(STEP).all() and len(m)==len(b)*5
    return b,m,v,x


def features(b,x):
    hi,lo,o,c = [np.rint(b[name]*1e4) for name in ['high','low','open','close']]
    base = c.shift(12)
    trend = np.sign(c-base)
    width = hi.rolling(3).max()-lo.rolling(3).min()
    ready = np.isfinite(x.values).all(1)
    mask = ready & ((c-base).abs()*400>=base) & (width*400<c)
    f = dict(hour=(c-base).abs()/base, last=trend*(c/c.shift(1)-1),
             recent=trend*(c/c.shift(3)-1), prior=trend*(base/c.shift(48)-1))
    for n in [12,48]:
        f[f'pull{n}'] = np.where(trend>0,hi.rolling(n).max()-c,c-lo.rolling(n).min())/c
    f['range15'] = width/c
    f['range45'] = (hi.rolling(9).max()-lo.rolling(9).min()).shift(3)/base
    f['efficiency'] = (c-base).abs()/c.diff().abs().rolling(12).sum()
    f['activity'] = b.volume.rolling(3).mean()/b.volume.shift(3).rolling(9).mean()
    f['wick'] = trend*(hi+lo-o-c).rolling(3).sum()/c
    a = pd.DataFrame(f)
    mask &= np.isfinite(a.values).all(1)
    return a,np.where(mask,-trend,0).astype(int)


def training_events(ticks,valid,end):
    # Last fit can see only minutes strictly before its calibration segment.
    ids = np.flatnonzero(valid[:end-H])
    groups = []
    for j in np.array_split(ids,12):
        _,first,touch,close,_ = classify(ticks[:end*5],j,0,0)
        keep = (touch==close)&(touch!=0)
        keep_j = j[keep]
        groups.append(pd.DataFrame(dict(j=keep_j,side=touch[keep],
                      touch=(keep_j+1)*STEP+first[keep]*MINUTE,
                      second=classify(ticks[:end*5],keep_j,2,12)[0])))
    return pd.concat(groups,ignore_index=True)


def labels(rows,events,lo,hi,ticks,side):
    f = events[(events.j>=lo)&(events.j+H<hi)]
    start = cluster(f,30)
    early = (start>=(f.j.values+1)*STEP+12*MINUTE)&(f.second==f.side)
    hit = f[early].set_index('j').side.reindex(rows,fill_value=0).to_numpy()
    i = (rows+1)*5
    p = ticks[i+2,0].astype(np.int64)
    a,b,c = [side[rows]*(ticks[i+offset,3].astype(np.int64)-p) for offset in (29,44,59)]
    return np.c_[c>0,(a>0)&(b>0)&(c*5000>7*p)&(hit==side[rows])]


def fit(z,y):
    if np.unique(y).size==1:
        return dict(const=(int(sum(y))+1)/(len(y)+2))
    model = LogisticRegression(C=.01,tol=1e-9,max_iter=500).fit(z,y)
    assert model.n_iter_[0]<500
    return dict(coef=model.coef_[0].tolist(),bias=model.intercept_[0].item())


def predict(x,m):
    z = np.clip((x-m['center'])/m['scale'],-5,5)
    def head(h):
        if 'const' in h:
            return np.full(len(z),h['const'])
        return expit(z@h['coef']+h['bias'])
    a,b = [head(m[name]) for name in ['expiry','joint']]
    return np.c_[x[:,0],a,b,a*a*b]


def train(f,y,rows,cal):
    meta = dict(n=len(rows),nc=len(cal),success=y.sum(0).tolist(),
                digest=sha256(np.c_[rows,y].astype('<i4').tobytes()).hexdigest(),
                active=len(rows)>=100 and len(cal)>=50)
    if not meta['active']:
        return meta
    x = f[rows]
    center,scale = x.mean(0),x.std(0)
    scale[scale==0] = 1
    z = np.clip((x-center)/scale,-5,5)
    meta.update(center=center.tolist(),scale=scale.tolist(),
                expiry=fit(z,y[:,0]),joint=fit(z,y[:,1]))
    meta['cuts'] = np.quantile(predict(f[cal],meta),.99,axis=0).tolist()
    return meta


def cap(q,y,name):
    last = -D
    state = []
    for j,take in zip(q.j,q[name+'_raw'],strict=True):
        if not take:
            label = 'none'
        elif j-last<H:
            label = 'cooldown'
        elif j//D==last//D:
            label = 'daily'
        else:
            last = j
            masked = y in (2024,2025) and j//D in [364,454] and j%D>=D-H
            label = 'boundary' if masked else 'sent'
        state.append(label)
    return state


def group(task):
    k,y,out = task
    b,m,v,x = data(k,y)
    frame,side = features(b,x)
    schedule = range(275,len(b)//D,30)
    events = training_events(m,v,(schedule[-1]-60)*D)
    pieces,logs = [],[]
    arr = frame.values
    for d in schedule:
        lo,split,end = (d-275)*D,(d-60)*D,d*D
        train_all = np.arange(lo,split-H)
        ids = train_all[v[train_all] & (side[train_all]!=0)]
        yfit = labels(ids,events,lo,split,m[:split*5],side)
        c = np.arange(split,end-H)
        j = np.arange(end,min(end+30*D,len(b)-H))
        j = j[side[j]!=0]
        q = pd.DataFrame(dict(venue=k,year=y,day=d,t=b.t.values[j],j=j,side=side[j]))
        scores = np.full((len(j),4),np.nan)
        raw = np.zeros((len(j),4),bool)
        model = dict(features=list(frame),day=d)
        for s in [1,-1]:
            use = side[ids]==s
            rows = ids[use]
            cal = c[side[c]==s]
            assert (rows+H<split).all() and (cal+H<end).all()
            h = train(arr,yfit[use],rows,cal)
            model[str(s)] = h
            test = side[j]==s
            if h['active']:
                scores[test] = predict(arr[j[test]],h)
                raw[test] = scores[test]>=h['cuts']
            logs.append(dict(venue=k,year=y,day=d,side=s,fit=len(rows),cal=len(cal),
                        active=h['active'],expiry_pos=h['success'][0],joint_pos=h['success'][1],
                        eligible=int(sum(test)),**dict(zip(RULES,raw[test].sum(0),strict=True))))
        for i,r in enumerate(RULES):
            q[r+'_score'] = scores[:,i]
            q[r+'_raw'] = raw[:,i]
        pieces.append(q[raw.any(1)])
        (out/'models'/f'{k}-{y}-{d}.json').write_text(
            json.dumps(model,sort_keys=True,allow_nan=False,separators=(',',':'))+'\n')
    q = pd.concat(pieces,ignore_index=True)
    for r in RULES:
        q[r] = cap(q,y,r)
    print(k,y,[int(sum(q[r]=='sent')) for r in RULES],flush=True)
    return q,logs


def run(out):
    check()
    (out/'models').mkdir(parents=True,exist_ok=False)
    with ProcessPoolExecutor(2) as pool:
        pieces,counts = zip(*pool.map(group,[(k,y,out) for k,y in CASES]))
    f = pd.concat(pieces,ignore_index=True)
    assert not f.duplicated(['venue','t']).any()
    f.to_csv(out/'actions.csv.gz',index=False,compression=GZIP)
    pd.DataFrame([r for rows in counts for r in rows]).to_csv(out/'counts.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
