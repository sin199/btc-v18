"""Train only on the development prefix, then emit all 15-minute as-of states."""
import json
import os
from pathlib import Path
import sys
for var in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[var] = '1'
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

HERE = Path(__file__).resolve().parent
V23 = HERE.parents[1]
sys.path.insert(0,str(V23/'supervised'))
from core import archive, validate, COLS, START, TRAIN, CAL, END, STEP
M = 60000
DAY = 1440*M
PANEL = {'90d':(START+275*DAY,START+365*DAY),
         'recent':(1797465600000,1798714800000)}
SCREEN = 1798646400000  # 2026-12-31 00:00 Beijing


def bars(venue):
    more = pd.read_csv(V23/f'd8/flow/inputs/{venue}.csv.gz', usecols=COLS)
    latest = pd.read_csv(HERE/f'inputs/{venue}-1m.csv.gz')
    newest = latest.groupby((latest.t+STEP-1)//STEP,as_index=False).agg(
        t=('t','last'), open=('open','first'), high=('high','max'), low=('low','min'),
        close=('close','last'),volume=('volume','sum'))
    b = pd.concat([archive(venue,END),more,newest],ignore_index=True)
    validate(b)
    return b


def features(b):
    c, h, l, v = b.close,b.high,b.low,b.volume
    hi, lo = h.shift(3).rolling(24).max(),l.shift(3).rolling(24).min()
    width = (hi-lo).clip(lower=.01)
    loc = (c-lo)/width
    width_bp = 2e4*width/(hi+lo)
    eff = c.diff(24).abs()/c.diff().abs().rolling(24).sum().clip(lower=.01)
    fits = (h.rolling(3).max()<=hi) & (l.rolling(3).min()>=lo)
    box = fits & width_bp.between(40,250) & loc.between(.1,.9) & (eff<=.4)
    meta = pd.DataFrame(dict(t=b.t,price=c,lo=lo,hi=hi,eff=eff,width_bp=width_bp,
        loc=loc,inside=fits.astype(int),box=box.astype(int),trend=np.where(c>=c.shift(12),1,-1)))
    phase = (b.t%DAY)*2*np.pi/DAY
    common = dict(width=width_bp,sin=np.sin(phase),cos=np.cos(phase),eff=eff,
                  rvol=np.log(v/v.rolling(288).mean()))
    signed = dict(loc=2*loc-1)
    for n in (1,3,6,12,24,48,96,288):
        a, z = h.rolling(n).max(),l.rolling(n).min()
        r = c.diff(n)/width
        common['span'+str(n)] = (a-z)/width
        common['qty'+str(n)] = np.log(v.rolling(n).mean()/v.rolling(288).mean())
        common['vol'+str(n)] = np.sqrt(np.log(c).diff().pow(2).rolling(n).mean())*1e4
        signed['location'+str(n)] = (2*c-a-z)/(a-z).clip(lower=.01)
        signed['change'+str(n)] = r
        signed['path'+str(n)] = c.diff(n)/c.diff().abs().rolling(n).sum().clip(lower=.01)
    x,z = pd.DataFrame(common),pd.DataFrame(signed)
    return meta, np.stack([np.column_stack([x,side*z]) for side in (1,-1)])


def first(a):
    return np.where(a.any(1),a.argmax(1),999)


def target(b, meta, i, side):
    """Return strict binary training outcome. Indices start at the arrival candle."""
    assert max(i)+37 < len(b)
    path = i[:,None]+np.arange(1,38)
    h,l = b.high.to_numpy()[path],b.low.to_numpy()[path]
    p = b.close.to_numpy()[i+1,None]
    up = first(h>meta.hi.to_numpy()[i,None])
    dn = first(l<meta.lo.to_numpy()[i,None])
    good,bad = (up,dn) if side==1 else (dn,up)
    best,worst = (h,l) if side==1 else (l,h)
    take = first(side*(best[:,1:]-p) >= p*.01-1e-8)+1
    stop = first(side*(worst[:,1:]-p) <= -p*.005+1e-8)+1
    return ((good>=2)&(good<=24)&(good<bad)&(good<=take)&(take<=36)&(take<stop))


def cooldown(t, allowed):
    last = -195*M
    a = np.zeros(len(t),bool)
    for j in np.flatnonzero(allowed):
        if t[j] >= last+195*M:
            last=t[j]
            a[j]=True
    return a


def run(v):
    b = bars(v)
    meta, x = features(b)
    t = b.t.to_numpy()
    ok = (t%(15*M)==0) & (meta.box.to_numpy()==1) & (np.arange(len(t))>288)
    train = np.flatnonzero(ok & (t+245*M<=t[TRAIN]))
    cal = np.flatnonzero(ok & (t>=t[TRAIN]) & (t+245*M<=t[CAL]))
    assert (t[train[-1]]+245*M<=t[cal[0]] and t[cal[-1]]+245*M<=t[CAL])
    y = np.concatenate([target(b.iloc[:TRAIN],meta.iloc[:TRAIN],train,s) for s in (1,-1)])
    model = HistGradientBoostingClassifier(max_iter=60,max_leaf_nodes=7,learning_rate=.05,
        min_samples_leaf=80,l2_regularization=2,early_stopping=False,random_state=13)
    model.fit(np.vstack(x[:,train]),y)
    idx = np.flatnonzero((t>=t[TRAIN]) & (t%(15*M)==0))
    assert np.isfinite(x[:,idx]).all()
    scores = np.full((2,len(t)),np.nan)
    for j in range(2):
        scores[j,idx] = model.predict_proba(x[j,idx])[:,1]
    top = scores.max(0)
    cut = np.quantile(top[cal],.8)
    side = np.sign(scores[0]-scores[1])
    meta['up'],meta['down'] = scores
    meta['cut'] = cut
    # Run the same clock through all inter-panel gaps and the screenshot period.
    alerts = cooldown(t,ok & (top>=cut) & (side!=0) & (t>=t[CAL]))
    plain = cooldown(t,ok & (t>=t[CAL]))
    meta['B13'] = np.where(alerts,side,0).astype(int)
    meta['Follow'] = np.where(alerts,meta.trend,0)
    meta['Fade'] = -meta.Follow
    meta['Box'] = np.where(plain,meta.trend,0)
    meta['period'] = 'context'
    for label,(a,z) in PANEL.items():
        meta.loc[(t>=a)&(t+185*M<=z),'period']=label
    meta['venue'] = v
    out = meta[(t>=t[CAL]) & (t%(15*M)==0)]
    return out,dict(train=len(train),positives=int(y.sum()),cal=len(cal),cut=float(cut),
                    end_train=int(t[train[-1]]),end_cal=int(t[cal[-1]]))


if __name__ == '__main__':
    dest = Path(sys.argv[1]) if len(sys.argv)>1 else HERE
    dest.mkdir(parents=True,exist_ok=True)
    rows, info = [],{}
    for v in ['bn','okx']:
        g,info[v] = run(v)
        rows.append(g)
        print(v,info[v],g[g.B13!=0].period.value_counts().to_dict())
    (dest/'training.json').write_text(json.dumps(info,indent=2)+'\n')
    pd.concat(rows).to_csv(dest/'locked.csv.gz',index=False,
                            compression={'method':'gzip','mtime':0})
