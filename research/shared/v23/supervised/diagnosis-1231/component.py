"""Check recent G2 signs independently and decompose the fixed linear terms."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parents[1]/'d6'))
import local
import train_d6
from core import features, probability

def decompose(venue):
    markets=json.loads((ROOT/(venue+'.json')).read_text())
    b=pd.DataFrame([[int(r[0])+300000,*map(float,r[1:5]),float(r[6 if venue=='okx' else 5])] for r in markets],
        columns=['t','open','high','low','close','volume'])
    b.index=b.t
    l=local.load(venue)
    d=train_d6.load(venue)
    lscore=local.predict(b,l)
    dscore=train_d6.predict(b,d)
    d1=json.loads((ROOT.parents[1]/'forward'/'weights'/(venue+'.json')).read_text())
    X=features(b.reset_index(drop=True))
    assert list(X)==d1['features']
    Z=X.to_numpy()[288:]
    old=np.column_stack([np.where(probability(a,Z)[:,1]+probability(c,Z)[:,1]>1,1,-1)
                         for a,c in d1['heads']])
    L=local.features(b)
    D=train_d6.features(b)
    np.testing.assert_array_equal(L[:,20],L[:,22])
    np.testing.assert_array_equal(L[:,20],L[:,23])
    recent=pd.read_csv(ROOT/'votes.csv').query('venue==@venue')
    assert len(recent)==840
    for r in recent.itertuples():
        i=b.index.get_loc(r.t)
        j=(30,45,60).index(r.h)
        close=b.close.to_numpy()
        delta=lambda k:(close[i]/close[i-k]-1)*10000
        vol=((b.high-b.low)/b.close).iloc[i-11:i+1].mean()*1e4
        limit=min(45,max(15,np.floor(vol*10+.5)/10))
        side=np.sign(lscore[i,j])
        signD6=np.sign(dscore[i,j])
        sideD1=old[i-288,j]
        reverse=lambda k:side*delta(k)<=-limit+1e-8
        allowed=side in (signD6,sideD1) and not (reverse(1) or reverse(3) and reverse(12))
        actual=np.sign(close[i+r.h//5]-close[i])
        assert abs(lscore[i,j]-r.l1)<.00000501 and abs(dscore[i,j]-r.d6)<.00000501
        assert (r.d1,r.g2,r.actual)==(sideD1,side if allowed else 0,actual)
        assert r.weakOnly==int(bool(r.g2) and side!=sideD1 and abs(dscore[i,j])<d['cuts'][j])
        if not (venue=='okx' and '2026-12-31T16:35'<=r.beijing<='2026-12-31T17:10'):
            continue
        terms=L[i]*l['coef'][j]
        broad=D[i]*d['coef'][j]
        assert np.isclose(terms.sum(),lscore[i,j]) and np.isclose(broad.sum(),dscore[i,j])
        yield dict(time=r.beijing,h=r.h,shown=r.g2,actual=r.actual,d1=r.d1,
                   weak=r.weakOnly,l1=lscore[i,j],l1_60m=terms[20:24].sum(),
                   l1_rest=terms[:20].sum()+terms[24],d6=dscore[i,j],
                   d6_cut=d['cuts'][j],change5=delta(1),change15=delta(3),
                   change60=delta(12),guardBp=limit)

out=pd.DataFrame([row for venue in ('okx','bn') for row in decompose(venue)])
print(out.to_csv(index=False,float_format='%.5f'),end='')
