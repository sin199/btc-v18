"""Post-result diagnostic. No fitting, prediction or threshold changes."""
from pathlib import Path
import sys
import json
import numpy as np
import pandas as pd

D = Path(__file__).resolve().parent
DAY = 86_400_000
FIRST = 1733011200000
END = 1796083200000
MODELS = 'ALVS'


def classify(fast, slow, include_unknown):
    def eligible(frame):
        ok = frame.fresh.eq(1)&frame.touch.ne(0)&frame.touch.eq(frame.actual)
        timely = frame.timing.eq('confirmed')
        if include_unknown:
            timely |= frame.timing.eq('uncertain')
        return frame.touch.where(ok&timely,0)
    a,b = eligible(fast),eligible(slow)
    joint = a.ne(0)&a.eq(b)
    exact = joint & a.eq(fast.side)
    field = 'possible' if include_unknown else 'strict'
    assert (exact==(fast[field]*slow[field]).astype(bool)).all()
    return pd.DataFrame(dict(opportunity=joint, right=exact, opposite=joint&~exact,
                  conflict=(a*b<0), only_fast=a.ne(0)&b.eq(0), only_slow=a.eq(0)&b.ne(0),
                  neither=a.eq(0)&b.eq(0), same_end=fast.actual.ne(0)&fast.actual.eq(slow.actual),
                  hit2=fast.actual.eq(fast.side), hit5=slow.actual.eq(slow.side)))


def resample(times, flags, fields, compare):
    # Directly gather 730 day indices per draw, without production prefix sums.
    d = (times.to_numpy()-FIRST)//DAY
    n = (END-FIRST)//DAY
    assert d.min()>=0 and d.max()<n
    start = np.random.default_rng(2303).integers(0,n,size=(10000,(n+6)//7))
    idx = ((start[:,:,None]+np.arange(7))%n).reshape(len(start),-1)[:,:n]
    def samples(a):
        v = np.bincount(d,weights=np.asarray(a,int),minlength=n)
        return np.r_[v.sum(), v[idx].sum(axis=1)]
    rates = {}
    for m in MODELS:
        f = flags[m]==1
        sent, joint, good = (samples(f),samples(f&fields.right),samples(f&fields.opportunity))
        assert min(good)>0
        rates[m] = dict(joint=joint/sent,opportunity=good/sent,conditional=joint/good,
                        hit2=samples(f&fields.hit2)/sent,hit5=samples(f&fields.hit5)/sent)
    rows = []
    for k in rates['L']:
        for m in MODELS:
            ref = rates['L'][k]
            z = ref if m=='L' else ref-rates[m][k]
            name = 'L' if m=='L' else 'L-'+m
            a,b = np.percentile(z[1:],[2.5,97.5])
            if k in ('joint','hit2','hit5'):
                saved = compare.loc[(k,name)]
                np.testing.assert_allclose([a,b,z[0]],saved[['lo','hi','estimate']],atol=1e-12,rtol=0)
            rows.append(dict(field=k,model=name,point=z[0],low=a,high=b))
    return rows


def old_case(arc):
    archive = D.parent/'receipt-flow'/'results'
    picked = pd.read_csv(archive/'decisions.csv')
    raw = pd.read_csv(archive/'paths.csv')
    p = raw[(raw.lag==3)&(raw.t.isin(picked.t[picked.F==1]))].merge(
            picked[['t','side']],on='t',validate='1:1')
    old = p.fresh.eq(1)&p['first'].ge(5)&p.touch.eq(p.side)
    timed = old & p.side.eq(p.actual)
    with np.load(arc/'index_gap/rank-market/first.npz') as market:
        k = ((p.t-1701388800000)//60000+3).to_numpy()
        delay,px = market['delay'],market['price'].astype('int64')
        early_quote = (p['first']==5)&(delay[k+5]<delay[k])
        crossed = (px[k+5]-p.entry).abs()*500>=p.entry
    return dict(n=len(p),minute_only=int(old.sum()),also_end=int(timed.sum()),
                minute5_with_offset=int((old&(p['first']==5)&p.entry_ms.gt(0)).sum()),
                confirmed=int((timed&~early_quote).sum()),
                unknown=int((timed&early_quote&~crossed).sum()),
                too_soon=int((timed&early_quote&crossed).sum()))


def run(arc,out,report):
    q = pd.read_csv(out/'calls.csv').set_index('t')
    q['A'] = 1
    p = pd.read_csv(out/'paths.csv')
    fast,slow = [p[p.lag==v].set_index('t').loc[q.index] for v in [2,5]]
    assert q.side.equals(fast.side) and q.side.equals(slow.side)
    rows = []
    for upper in [False,True]:
        fields = classify(fast,slow,upper)
        for m in MODELS:
            for sign in [0,1,-1]:
                selected = fields[q[m].eq(1)&((sign==0)|q.side.eq(sign))]
                a = selected.sum()
                assert a.opportunity+a.conflict+a.only_fast+a.only_slow+a.neither==len(selected)
                assert a.right+a.opposite==a.opportunity
                rows.append(dict(bound='upper' if upper else 'lower',model=m,side=sign,
                    n=len(selected),**a.to_dict(),opportunity_rate=a.opportunity/len(selected),
                    accuracy_given_opportunity=a.right/a.opportunity,coin_expected=a.opportunity/2,
                    joint_rate=a.right/len(selected)))
        if not upper:
            intervals = resample(q.index,q,fields,
                        pd.read_csv(out/'paired.csv').set_index(['field','model']))
    report.mkdir(exist_ok=False)
    pd.DataFrame(rows).to_csv(report/'split.csv',index=False)
    pd.DataFrame(intervals).to_csv(report/'intervals.csv',index=False)
    with (report/'prior.json').open('x') as f:
        json.dump(old_case(arc),f,sort_keys=True,indent=2)
        f.write('\n')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('enable assertions')
    run(*map(Path,sys.argv[1:]))
