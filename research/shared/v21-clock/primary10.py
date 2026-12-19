"""Predeclared three primary statistics, resampling whole UTC days together."""
import numpy as np
import pandas as pd

from collect10 import DAY, END, SLOT
from market6 import HISTORY

METRICS = ("mean110","vs_late","vs_early")


def paired(x):
    valid = (~x.s110 | x.late_funded.notna()) & (
        ~x.s000 | (x.late_funded.notna() & x.early_funded.notna()))
    g = x.loc[valid]
    new = g.late_funded.where(g.s110,0.)
    diffs = pd.DataFrame(dict(new=new, late=new-g.late_funded.where(g.s000,0.),
                              early=new-g.early_funded.where(g.s000,0.),
                              n=g.s110.astype(int),slots=1),index=g.index)
    assert np.isfinite(diffs).all().all()
    return diffs


def ratios(total):
    denominator = total[:,[3,4,4]]
    return np.divide(total[:,:3],denominator,out=np.full((len(total),3),np.nan),
                     where=denominator>0)


def bootstrap(days):
    n = len(days)
    starts = np.random.default_rng(2110).integers(n,size=(10000,(n+27)//28))
    sums = np.vstack([np.zeros(days.shape[1]),np.tile(days,(2,1)).cumsum(axis=0)])
    length = np.minimum(28,n-np.arange(0,n,28))
    return ratios((sums[starts+length]-sums[starts]).sum(axis=1))


def primary(g,venue):
    times = np.arange(HISTORY,END-SLOT,SLOT)
    np.testing.assert_array_equal(g.t,times[times%DAY!=0])
    values = paired(g)
    n = (END-HISTORY)//DAY
    daily = values.groupby((g.loc[values.index,"t"]-HISTORY)//DAY).sum().reindex(
        range(n),fill_value=0).to_numpy()
    point = ratios(daily.sum(axis=0,keepdims=True))[0]
    selected = g.loc[g.s110]
    x = selected.dropna(subset=["late_funded"])
    net = x.late_funded
    ranked = x.groupby("source_episode").late_funded.sum().nlargest(2)
    assert (x.source_episode>=0).all()
    other = x[~x.source_episode.isin(ranked.index)]
    risk = dict(venue=venue,slots=len(g),complete=len(values),selected=len(selected),
                fills=len(x),episodes=x.source_episode.nunique(),win=(net>0).mean(),
                mean110=point[0],vs_late=point[1],vs_early=point[2],
                stress=x.late_stress_funded.mean(),delay=x.delay_funded.mean(skipna=False),
                ex3=net.sort_values().iloc[:-3].mean(),ex2=other.late_funded.mean(),
                left=len(other),removed_bp=ranked.sum(),total=net.sum(),
                worst=net.min(),best=net.max())
    intervals = []
    tests = []
    def test(key,value,passed):
        tests.append(dict(venue=venue,criterion=key,value=value,passed=bool(passed)))
    if venue=="bn":
        boot = bootstrap(daily)
        for k,name in enumerate(METRICS):
            draws = boot[np.isfinite(boot[:,k]),k]
            lo,hi = np.quantile(draws,[1/120,119/120]) if len(draws) else (np.nan,np.nan)
            intervals.append(dict(metric=name,estimate=point[k],valid=len(draws),lo=lo,hi=hi))
            test(name+"_draws",len(draws),len(draws)>=9900)
            test(name+"_lower",lo,lo>0)
    else:
        for name,bp in zip(METRICS,point,strict=True):
            test(name,bp,bp>0)
    test("missing",len(g)-len(values),len(g)==len(values))
    test("fills",len(x),len(x)>=30)
    for key in ("stress","delay","ex3","ex2"):
        test(key,risk[key],risk[key]>0)
    return risk,intervals,tests
