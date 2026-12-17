"""Fixed A02 timing model. All inputs end at the decision close."""
from contextlib import chdir
from pathlib import Path
import os
import sys

for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[key] = "1"

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from common import load, N, D
from simulate import factors

BASE = ("Price", "R15", "Neutral")
METHODS = (*BASE, "A02", "Vol")
FOLDS = (275, 305, 335)
BAR = 300000


def snapshot(market):
    with chdir(ROOT):
        bars = load(market)
        sigma, _, _, valid = factors(bars, market)
    ref = pd.read_csv(ROOT / "ref/scores.csv", float_precision="round_trip")
    return bars, sigma, valid, ref[ref.k == market].copy()


def features(b):
    close = b[:,4]
    r = np.r_[np.nan, np.log(close[1:] / close[:-1])]
    amplitude = np.log(b[:,2] / b[:,3])
    features = {}
    for w in (3,12,48,288):
        for name, data in (("rms",r*r), ("range",amplitude), ("btc",b[:,5])):
            mean = pd.Series(data).rolling(w).mean().to_numpy()
            value = np.sqrt(mean) if name=="rms" else mean
            features[f"{name}_{w}"] = np.log(np.maximum(value, 1e-12))
    ts = b[:,0].astype("int64") + BAR
    phase = 2*np.pi*(ts%86400000)/86400000
    for harmonic in (1,2):
        features[f"sin{harmonic}"] = np.sin(harmonic*phase)
        features[f"cos{harmonic}"] = np.cos(harmonic*phase)
    features["weekend"] = ((ts//86400000+3)%7>=5).astype(float)
    return pd.DataFrame(features)


def future_rms(close):
    # Row i covers the returns ending at i+1,...,i+12. Never pass this vector as X.
    r = np.log(close[1:] / close[:-1])
    rv = np.sqrt(np.mean(np.lib.stride_tricks.sliding_window_view(r*r,12),axis=1))
    return np.r_[np.maximum(rv,1e-12), np.full(12,np.nan)]


def windows(seg, valid):
    i = np.arange(len(valid))
    lo = (seg-90)*D
    a = (seg-30)*D
    b = seg*D
    fit = np.flatnonzero(valid & (i>=lo) & (i+12<a))
    cal = np.flatnonzero(valid & (i>=a) & (i+12<b))
    test = np.flatnonzero(valid & (i>=b) & (i<(seg+30)*D) & (i+12<N))
    assert fit[-1]+12<cal[0] and cal[-1]+12<test[0] and test[-1]+12<N
    return fit, cal, test


def fire(i, choice, score, cutoff):
    out = np.zeros(len(i), dtype=int)
    last = -100
    for j in np.flatnonzero((choice!=0)&(score>=cutoff)):
        if i[j]-last>6:
            last = i[j]
            out[j] = choice[j]
    return out


def estimate(market, b, sigma, valid, ref):
    x = features(b)
    future = future_rms(b[:,4])
    parts, folds, parameters = [], [], []
    for seg in FOLDS:
        train, cal, test = windows(seg,valid)
        both = np.r_[cal,test]
        z = ref.loc[ref.seg==seg].reset_index(drop=True)
        np.testing.assert_array_equal(z.i,both)
        np.testing.assert_array_equal(z.test,both>=seg*D)
        np.testing.assert_allclose(z.sigma,sigma[both],rtol=1e-12)
        scale = StandardScaler().fit(x.iloc[train])
        observed = np.log(future[train]/sigma[train])
        model = Ridge(alpha=100.,solver="cholesky").fit(scale.transform(x.iloc[train]),observed)
        predicted = np.clip(model.predict(scale.transform(x.iloc[both])),-np.log(2),np.log(2))
        ratio = np.exp(predicted)
        parameters.append(dict(market=market,seg=seg,intercept=model.intercept_,**dict(zip(x.columns,model.coef_))))
        rows = dict(i=test,market=market,seg=seg,ts_ms=b[test,0].astype("int64")+BAR,
                    sigma=sigma[test],forecast=sigma[test]*ratio[len(cal):])
        log_error = np.log(future[test]/sigma[test])
        stats = dict(market=market,seg=seg,train=len(train),cal=len(cal),available=len(test),
                     excluded=min(N-12,(seg+30)*D)-seg*D-len(test),train_label_end=train[-1]+12,
                     cal_start=cal[0],cal_label_end=cal[-1]+12,test_start=test[0],
                     base_mae=np.mean(abs(log_error)),forecast_mae=np.mean(abs(log_error-predicted[len(cal):])))
        for m in METHODS:
            prefix = m if m in BASE else "Neutral"
            up, down = (z[prefix+key].to_numpy() for key in ("Up","Dn"))
            direction = np.sign(up-down).astype(int)
            q = np.maximum(up,down)
            if m=="A02":
                q = q*ratio
            if m=="Vol":
                q = sigma[both]*ratio
            cutoff = np.quantile(q[:len(cal)],0.98)
            if m in BASE:
                np.testing.assert_allclose(cutoff,z[m+"Cut"],rtol=1e-12)
            stats[m+"_cut"] = cutoff
            rows[m+"_cut"] = cutoff
            rows[m+"_score"] = q[len(cal):]
            rows[m+"_direction"] = direction[len(cal):]
        parts.append(pd.DataFrame(rows))
        folds.append(stats)
    out = pd.concat(parts,ignore_index=True)
    assert out.i.is_unique and out.i.is_monotonic_increasing
    for m in METHODS:
        out[m] = fire(*(out[key].to_numpy() for key in ("i",m+"_direction",m+"_score",m+"_cut")))
    return out, folds, parameters
