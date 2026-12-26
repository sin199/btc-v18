"""Check minute paths, carry, anomaly masks and whole-market timestamps without price.py."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from check_inputs import series, utc, ROOT, M

ORG = utc('2021-11-01')
TEST = utc('2023-12-01')


def at_price(ref,hi,lo):
    top = hi*10000 >= 10020*ref
    bottom = lo*10000 <= 9980*ref
    return 2 if top and bottom else 1 if top else -1 if bottom else 0


def detect(data, i, valid):
    if not valid[i:i+30].all():
        return 3,-1
    start=data[i,0]
    for minute in range(30):
        sign=at_price(start,data[i+minute,1],data[i+minute,2])
        if sign:
            return sign,minute
    return 0,-1


def check_waves(b, valid):
    expected=[]
    for i in range((TEST-ORG)//M,len(b)-30,5):
        if not valid[i+30]:
            continue
        side,age=detect(b,i,valid)
        if abs(side)!=1 or age<5:
            continue
        if (b[i+30,0]-b[i,0])*side*500 >= b[i,0]:
            expected.append(((i+age)*M+ORG, i*M+ORG, side))
    kept=[]
    for hit,start,side in sorted(expected):
        if not kept or hit>=kept[-1][2]+60*M:
            kept.append((start,side,hit))
    given=pd.read_csv(ROOT/'valuation/waves.csv')
    assert list(given)==['anchor','side','touch']
    np.testing.assert_array_equal(kept,given.values)
    return len(expected),len(kept)


def run(cache):
    p=series(cache,'perp')
    b=np.rint(p[:,1:5]*100).astype('int64')
    valid=p[:,5]>0
    ok=valid & (series(cache,'spot')[:,5]>0)
    marks=series(cache,'mark')[:,1]
    ok &= np.isfinite(marks)
    rate=series(cache,'fee')
    assert len(marks)==len(rate)*480
    rows=pd.read_csv(ROOT/'valuation/prices.csv.gz')
    exp=[]
    t0=pd.read_csv(ROOT/'locked/decisions.csv.gz').t
    for delay in [1,5]:
        for t in t0:
            base=(t-ORG)//M
            i=base+delay
            good=valid[base:i].all()
            late=good and any(at_price(b[base-1,3],h,l) for h,l in b[base:i,1:3])
            sign,age=detect(b,i,valid) if good else (3,-1)
            rec={'t':t,'delay':delay,'entry':b[i,0]/100 if valid[i] else np.nan,'late':int(late),
                 'first':sign,'lead':age,'opportunity':int(not late and age>=5 and abs(sign)==1),
                 'anomaly':int(not ok[base-245:base+66].all())}
            for h in [15,30,60]:
                j=i+h
                k=(i//480+1)*480
                crossed=k<=j
                f=0.
                if crossed:
                    f=rate[k//480,1]*marks[k-1]
                a=rec['entry']
                y=b[j,0]/100 if valid[j] else np.nan
                rec.update({f'exit{h}':y,f'dir{h}':int(y>a)-int(y<a),f'cross{h}':int(crossed),
                            f'fund{h}':10000*f/a, f'gross{h}':(y/a-1)*10000})
            exp.append(rec)
    df=pd.DataFrame(exp)
    pd.testing.assert_frame_equal(df,rows,check_dtype=False,rtol=0,atol=1.e-8)
    count,unique=check_waves(b,valid)
    return dict(rows=len(exp),windows=3*len(exp),market_anchors=count,distinct_waves=unique,
                missing_funding_30=int(df.fund30.isna().sum()),
                price_delta_bp=float(np.nanmax(np.abs(df.gross30-rows.gross30))))


if __name__=='__main__':
    assert __debug__
    out=run(Path(sys.argv[1]))
    with Path(sys.argv[2]).open('x') as f:
        print(json.dumps(out,sort_keys=True,indent=2),file=f)
    print(out)
