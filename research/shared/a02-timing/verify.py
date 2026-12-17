"""A02 checks independent of the prediction and event-pairing implementations."""
import argparse
from pathlib import Path
import os
for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
    os.environ[key]="1"
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
D=288
H=300000
METHODS=("Neutral","Price","R15","A02","Vol")


def verify_fit(b, ref, x, valid, k):
    # Normal equations and direct trailing convolutions instead of sklearn/rolling.
    close=b[:,4]
    r2=np.r_[0,np.diff(np.log(close))**2]
    def mean(y,w):
        return np.convolve(y,np.ones(w)/w,mode="full")[:len(y)]
    rms=lambda w: np.sqrt(mean(r2,w))
    sigma=np.sqrt((mean(r2,12)+mean(r2,288))/2)
    values=[]
    for w in (3,12,48,288):
        for z in (rms(w),mean(np.log(b[:,2]/b[:,3]),w),mean(b[:,5],w)):
            values.append(np.log(np.maximum(z,1e-12)))
    clock=(b[:,0].astype(np.int64)+H)//H
    phi=2*np.pi*(clock%D)/D
    values.extend([np.sin(phi),np.cos(phi),np.sin(2*phi),np.cos(2*phi),((clock//D+3)%7)>=5])
    X=np.column_stack(values)
    i=np.arange(len(b))
    for fold in (275,305,335):
        tr=i[valid&(i>=(fold-90)*D)&(i+12<(fold-30)*D)]
        y=np.log(np.maximum(rms(12)[tr+12],1e-12)/sigma[tr])
        z=ref[ref.seg==fold]
        test=x[x.seg==fold]
        assert tr[-1]+12<z.i.min() and z[~z.test].i.max()+12<test.i.min()
        np.testing.assert_array_equal(z[z.test].i,test.i)
        std=X[tr].std(0)
        design=(X-X[tr].mean(0))/std
        a=design[tr]
        coef=np.linalg.solve(a.T@a+100*np.eye(a.shape[1]),a.T@(y-y.mean()))
        q=np.exp(np.clip(design[z.i]@coef+y.mean(),np.log(.5),np.log(2)))
        pred=sigma[z.i]*q
        np.testing.assert_allclose(test.forecast,pred[z.test],rtol=1e-8,atol=1e-12)
        for m,score in (("Vol",pred),("A02",np.maximum(z.NeutralUp,z.NeutralDn).values*q)):
            np.testing.assert_allclose(test[m+"_cut"],np.quantile(score[~z.test],.98),rtol=1e-8)
            np.testing.assert_allclose(test[m+"_score"],score[z.test],rtol=1e-8,atol=1e-12)
    print(k,"sixteen continuous covariates + weekend flag checked")


def rebuild(b, mask):
    prices=b[:,4]
    shock=np.zeros(len(b),int)
    move=(prices[12:]-prices[:-12])*10000/prices[:-12]
    shock[12:]=np.where(abs(move)>=100-1e-8,np.sign(move),0)
    for t in np.flatnonzero(shock):
        s=shock[t]
        if t<275*D+12 or s in shock[t-12:t]:
            continue
        start=t-12
        first=next(j for j in range(start+1,t+1)
                   if s*(prices[j]-prices[start])*1e4/prices[start]>=25-1e-8)
        eligible=[]
        for j in range(start,min(t-1,first)):
            if s*(prices[t]-prices[j])*1e4/prices[j]<75-1e-8:
                continue
            op=b[j+2,1]
            if s*(prices[t]-op)*1e4/op>=50-1e-8:
                eligible.append(j)
        early=[j for j in eligible if first-j>=2]
        yield t,s,first,eligible,len(early),sum(j in mask for j in early)


def check(dest):
    def read(name):
        return pd.read_csv(dest/name,float_precision="round_trip")
    trace=read("decisions.csv.gz")
    events,alerts,summ,paired=[read(s+".csv") for s in ("events","alerts","summary","paired")]
    # Reuse only the archival input mask for training. Rebuild all event IDs and model forecasts.
    import sys
    from contextlib import chdir
    sys.path.insert(0,str(ROOT))
    from simulate import factors
    frozen=pd.read_csv(ROOT/"ref/scores.csv",float_precision="round_trip")
    for k in ("bn","okx"):
        b=np.fromfile(ROOT/("binance.bin" if k=="bn" else "okx.bin"),dtype="<f8").reshape(365*D,-1)
        x=trace[trace.market==k]
        ref=frozen[frozen.k==k]
        with chdir(ROOT):
            valid=factors(b,k)[-1]
        verify_fit(b,ref,x,valid,k)
        np.testing.assert_array_equal(x.i,np.flatnonzero(valid&(np.arange(len(b))>=275*D)&(np.arange(len(b))+12<len(b))))
        np.testing.assert_array_equal(x.ts_ms,b[x.i,0]+H)
        raw=list(rebuild(b,set(x.i)))
        for m in METHODS:
            name=m if m in ("Neutral","Price","R15") else "Neutral"
            tape=ref[ref.test]
            side=np.sign(tape[name+"Up"]-tape[name+"Dn"]).astype(int)
            np.testing.assert_array_equal(side,x[m+"_direction"])
            picks={}
            last=-1
            for i,s,q,c in zip(x.i,side,x[m+"_score"],x[m+"_cut"]):
                if s and q>=c and i>=last+7:
                    picks[i]=s
                    last=i
            assert [(i,s) for i,s in zip(x.i,x[m]) if s]==list(picks.items())
            a=alerts[(alerts.market==k)&(alerts.method==m)]
            e=events[(events.market==k)&(events.method==m)]
            assert list(zip(a.i,a.s))==list(picks.items()) and len(e)==len(raw)
            matched={}
            for row,(t,d,first,eligible,possible,usable) in zip(e.itertuples(),raw):
                assert (t,d,first,possible,usable)==(row.e,row.d,row.first,row.possible,row.usable)
                j=next((v for v in eligible if picks.get(v)==d and v not in matched),None)
                assert (j is not None)==row.hit
                assert row.early==(j is not None and first-j>=2)
                if j is not None:
                    assert row.hitT==b[j,0]+H and row.before_min==(first-j)*5
                    matched[j]=(t,row.early)
            for row in a.itertuples():
                assert row.hit==(row.i in matched)
                if row.hit:
                    assert matched[row.i]==((row.hitT-H-b[0,0])/H,row.early)
            p=b[a.i+2,1]; q=b[a.i+12,4]; s=a.s.to_numpy()
            np.testing.assert_allclose(a.net_bp,(1e4*s*(q-p)-7*(p+q)-.001*s*(p-q))/p,atol=1e-8)
            np.testing.assert_array_equal(a.right,(q-b[a.i,4])*s>0)
            stat=summ[(summ.market==k)&(summ.method==m)&(summ.side==0)].iloc[0]
            assert (stat.alerts,stat.hits,stat.early)==(len(a),len(matched),sum(y for t,y in matched.values()))
        # Replay the paired bootstrap by indexing daily aggregates, not matrix multiplication.
        sub=events[(events.market==k)&events.method.isin(["A02","Neutral"])]
        wide=sub.pivot(index=["day","e"],columns="method",values="early").astype(int)
        by_day=(wide.A02-wide.Neutral).groupby(level=0).agg(["sum","size"]).reindex(range(275,365),fill_value=0)
        rng=np.random.default_rng(202602)
        blocks=rng.integers(0,90,(10000,13))
        idx=np.stack([(blocks[:,j//7]+j%7)%90 for j in range(90)],axis=1)
        counts=by_day.to_numpy()[idx].sum(1)
        ratios=counts[counts[:,1]>0,0]/counts[counts[:,1]>0,1]
        row=paired[paired.market==k].iloc[0]
        np.testing.assert_allclose(np.quantile(ratios,[.0125,.9875]),[row.lo,row.hi])
    print("PASS",len(trace),"eligible closes,",len(alerts),"alerts,",len(events),"method-event rows")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("results",type=Path,nargs="?",default=HERE/"results")
    check(p.parse_args().results)
