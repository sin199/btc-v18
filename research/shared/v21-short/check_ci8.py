"""Independent day-frequency audit of V21 R8, including reweighted matched strata."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

DAY = 86_400_000
START, END = 1640995200000, 1797379200000
METRICS = ("net", "adjusted", "first")


def _samples(frame):
    dates = pd.to_datetime(frame.t, unit="ms", utc=True)
    days = ((frame.t.to_numpy()-START)//DAY).astype(int)
    chosen = frame.chosen.to_numpy(dtype=bool)
    returns = frame.funded.to_numpy(dtype=float)
    first = chosen & ~frame.episode.where(chosen).duplicated().to_numpy()
    # Adjacent bin numbers are the unselected / selected halves of the same stratum.
    cells = list(zip(dates.dt.year, dates.dt.hour, frame.band))
    strata, labels = pd.factorize(pd.MultiIndex.from_tuples(cells))
    bins = 2*strata+chosen
    width = 2*len(labels)

    def evaluate(weights):
        cash = returns*weights
        count = np.bincount(bins, weights=weights, minlength=width).reshape(-1,2)
        total = np.bincount(bins, weights=cash, minlength=width).reshape(-1,2)
        both = (count>0).all(axis=1)
        # Sum each matched group's selected cash less the cash that an equal
        # number of observations would earn at its unselected average.
        no, yes = count[both].T
        difference = total[both,1]-yes*total[both,0]/no
        numerators = [cash[chosen].sum(), difference.sum(), cash[first].sum()]
        denominators = np.array([weights[chosen].sum(), yes.sum(), weights[first].sum()])
        return np.divide(numerators, denominators, out=np.full(3,np.nan), where=denominators>0)

    n = (END-START)//DAY
    starts = np.random.default_rng(2108).integers(n, size=(10000,(n+27)//28))
    offsets = np.arange(28)
    samples = np.empty((len(starts)+1,3))
    samples[0] = evaluate(np.ones(len(frame),dtype=int))
    for k, begin in enumerate(starts, start=1):
        sampled = (begin[:,None]+offsets).ravel()[:n] % n
        samples[k] = evaluate(np.bincount(sampled, minlength=n)[days])
    return samples


def check(ledger, intervals):
    if not __debug__:
        raise RuntimeError("Enable assertions to audit intervals")
    frame = ledger[(ledger.period=="main") & (ledger.window=="open") & (ledger.venue=="bn")
                   & (ledger.side==-1) & (ledger.rule=="base") & (ledger.status=="fill")]
    frame = frame.sort_values("t")
    assert len(frame)==540 and frame.t.is_unique and frame.chosen.sum()==90
    assert frame.chosen.isin([False,True]).all() and frame.band.isin([0,1,2]).all()
    assert np.isfinite(frame.funded).all() and (frame.episode<=frame.t).all()
    assert ((frame.t>=START) & (frame.t<END) & (frame.t%DAY).isin([DAY//3,2*DAY//3])).all()
    table = intervals.set_index("metric", verify_integrity=True)
    assert set(table.index)==set(METRICS)
    for name, values in zip(METRICS, _samples(frame).T):
        point, draws = values[0], values[1:]
        valid = draws[np.isfinite(draws)]
        assert table.at[name,"valid"]==len(valid), name
        bounds = np.quantile(valid,[1/120,119/120]) if len(valid) else [np.nan,np.nan]
        reported = table.loc[name,["point","lo","hi"]].to_numpy(dtype=float)
        np.testing.assert_allclose(reported,[point,*bounds],rtol=0,atol=1e-8,err_msg=name)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("ledger",type=Path)
    cli.add_argument("intervals",type=Path)
    args = cli.parse_args()
    check(pd.read_csv(args.ledger), pd.read_csv(args.intervals))
    print("Verified V21 R8 net, adjusted and first estimates and paired intervals.")
