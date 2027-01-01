"""Adversarial prefix and label perturbations for X1. Run from directory containing x1.py."""
from x1 import np,pd,os,read,fit,design,cross,UTC,TRAIN,END,MIN,D,R
import sklearn
from pathlib import Path

pairs={v:read(v) for v in ('bn','okx')}
ix=np.arange(TRAIN+12,END-13)
ledger=pd.read_csv(R/'shared/v23/t9/replication/early_ledger.csv.gz',usecols=['t','h','delay','period'])
assert set(ledger.period)=={'early'} and set(ledger.t)==set(UTC[ix])
end=ledger.t+(ledger.h+ledger.delay)*MIN
assert end.max()<=UTC[-1]
print('last training label, first evaluation, last scored endpoint',pd.to_datetime([UTC[TRAIN-1],UTC[ix[0]],end.max()],unit='ms',utc=True))
assert (UTC[ix[0]]-UTC[TRAIN-1])//MIN==65
prior=pd.read_csv('locked.csv.gz',float_precision='round_trip')
for v,other in [('bn','okx'),('okx','bn')]:
    bars,prices=pairs[v]
    alternate=pairs[other][0]
    def feature(b,a):
        selfdata,selfin=design(b)
        return pd.concat([selfdata,cross(selfin,design(a)[1])],axis=1)
    original=feature(bars,alternate)
    for k in (TRAIN-1,ix[0],TRAIN+888,ix[len(ix)//2],ix[-1]):
        # shock all same-venue future values and current slow inputs; peer current and future
        b,a=bars.copy(),alternate.copy()
        b.loc[k+1:,:]*=1.35
        b.loc[k,['b','idx','mark']]*=.8
        a.loc[k:,:]*=.7
        a.loc[k,'b']*=.5
        shock=feature(b,a)
        pd.testing.assert_frame_equal(original.iloc[:k+1],shock.iloc[:k+1],check_exact=True)
        assert not original.iloc[k+1:].equals(shock.iloc[k+1:])
    print(v,'causal features unchanged through 5 cut points')
    for h in [30,45,60]:
        y=prices.to_numpy().reshape(-1,5)[:,4].copy()
        y[TRAIN:]=np.nan
        vote=prior[(prior.venue==v)&(prior.h==h)]
        for name,matrix in [('p0',design(bars)[0]),('p1',original)]:
            new=fit(matrix.to_numpy(),y,h,ix)
            np.testing.assert_array_equal(new,vote[name].to_numpy())
        print(v,h,'all probabilities unchanged after all posttraining labels were hidden')
