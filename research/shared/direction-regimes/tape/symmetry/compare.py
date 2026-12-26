"""Tabulate the effect of removing each constant, preserving the public price references."""
from hashlib import sha256
from pathlib import Path
import sys
import pandas as pd
import numpy as np
from tape.score import metrics, measures, cover, export, SIDES, LATE
from tape.source import ROOT, HERE, TEST

ALL=('G','C','F','C0','F0')
PAIRS=[('G','C'),('G','F'),('C','F'),('G','C0'),('G','F0'),('C','C0'),('F','F0'),('C0','F0')]


def run(sealed,prices,out):
    for rec in (ROOT/'SYMMETRY_LOCK.sha256').read_text().splitlines():
        digest,name=rec.split()
        if '/locked/' in name:
            assert sha256((sealed/Path(name).name).read_bytes()).hexdigest()==digest
    s=pd.read_csv(sealed/'directions.csv')
    assert (s.t>=TEST).all() and len(s)==665 and np.all(np.isin(s[list(ALL)],[-1,1]))
    x=pd.read_csv(prices/'quotes.csv.gz',float_precision='round_trip')
    waves=pd.read_csv(ROOT/'observed/primary_waves.csv.gz').query('touch>=@TEST')
    months=pd.to_datetime(s.t,utc=True,unit='ms').dt.strftime('%Y-%m').values
    assert len(set(months))==24
    stats,monthly,changes,recall,ci=[],[],[],[],[]
    draw=np.random.default_rng(26122605).integers(0,24,size=(10000,24))
    weights=np.vstack([np.ones(24,dtype=int),np.array([np.bincount(row,minlength=24) for row in draw])])
    for lag in LATE:
        z=x[(x.lag==lag)&(x.t>=TEST)].reset_index(drop=True)
        np.testing.assert_array_equal(s.t,z.t)
        rows={}
        rates={}
        for k in ALL:
            side=s[k].values
            hit=measures(z,side)
            rows[k]=hit['right'].astype(int)
            for group,label in SIDES:
                keep=np.ones(len(s),bool) if not label else side==label
                stats.append(dict(key=k,lag=lag,side=group,**metrics(hit,keep)))
            by=[]
            for m in sorted(set(months)):
                sel=months==m
                by.append(dict(month=m,key=k,lag=lag,n=int(sel.sum()),long=int((side[sel]>0).sum()),
                               short=int((side[sel]<0).sum()),right=int(rows[k][sel].sum()),
                               early=int(hit['early'][sel].sum()),net_bp=float(np.nanmean(hit['net_bp'][sel]))))
            monthly.extend(by)
            g=pd.DataFrame(by)
            rates[k]=(weights@g.right.values)/(weights@g.n.values)
            for shift in [0,59]:
                p=cover(s.t.values,side,waves,lag,shift)
                for label,d in SIDES:
                    filt=waves.side.values==d if d else np.ones(len(waves),bool)
                    result=(p*waves.side.values)[filt]
                    recall.append(dict(key=k,lag=lag,shift=shift,market=label,n=len(result),
                              aligned=int((result>0).sum()),opposite=int((result<0).sum()),miss=int((result==0).sum())))
        for a,b in PAIRS:
            diff=rows[b]-rows[a]
            for lab,v in [('all',0),('long_to_short',1),('short_to_long',-1)]:
                flipped=s[a].values!=s[b].values
                if v:
                    flipped&=s[a].values==v
                effect=diff[flipped]
                changes.append(dict(old=a,new=b,lag=lag,switch=lab,n=len(effect),rescued=(effect==1).sum(),
                               lost=(effect==-1).sum(),neither=(effect==0).sum(),delta=int(effect.sum())))
            gap=rates[b]-rates[a]
            lo,hi=np.quantile(gap[1:],[.0125,.9875])
            ci.append(dict(old=a,new=b,lag=lag,main=int(lag==150 and b=='F0' and a in ('G','C0')),
                           difference=gap[0],low=lo,high=hi))
    out.mkdir()
    summary=export(stats,out,'summary.csv')
    export(monthly,out,'monthly.csv')
    export(changes,out,'changes.csv')
    export(recall,out,'recall.csv')
    bands=export(ci,out,'intervals.csv')
    print(summary.query('side=="all"')[['key','lag','n','right','rate','early','net_bp']].to_string(index=False))
    print(bands[bands.main==1].to_string(index=False))


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
