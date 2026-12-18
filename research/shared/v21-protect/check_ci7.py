"""Independent frequency-weighted audit of V21 R7's three paired intervals."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

DAY = 86_400_000
START, END = 1640995200000, 1797379200000
METRICS = ("net", "delta", "tail_delta")


def _estimates(values, days):
    """Column order is atr_stop, hold. Draw zero uses the original observations."""
    n = (END-START)//DAY
    starts = np.random.default_rng(2107).integers(n, size=(10000,(n+27)//28))
    offsets = np.arange(28)
    weights = np.ones((len(starts)+1,len(values)), dtype=np.int64)
    for row, first in enumerate(starts, start=1):
        sampled = (first[:,None]+offsets).ravel()[:n] % n
        weights[row] = np.bincount(sampled, minlength=n)[days]

    counts = weights.sum(axis=1)
    weights = weights[counts>0]
    counts = counts[counts>0]
    k = (counts+19)//20

    def lower_tail(x):
        # Repeated copies of the boundary trade only enter up to the kth observation.
        order = np.argsort(x)
        cumulative = weights[:,order].cumsum(axis=1)
        copies = np.diff(np.minimum(cumulative,k[:,None]),axis=1,prepend=0)
        np.testing.assert_array_equal(copies.sum(axis=1),k)
        return (copies*x[order]).sum(axis=1)/k

    candidate, baseline = values.T
    net = (weights*candidate).sum(axis=1)/counts
    delta = (weights*(candidate-baseline)).sum(axis=1)/counts
    return net, delta, lower_tail(candidate)-lower_tail(baseline)


def check(book, intervals):
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    group = book[(book.period=="main") & (book.venue=="bn") & (book.delay==5)
                 & book.rule.isin(["hold","atr_stop"])]
    paired = group.pivot(index="t", columns="rule", values="funded")[["atr_stop","hold"]]
    values = paired.to_numpy(dtype=float)
    t = paired.index.to_numpy()
    assert len(paired)==195 and np.isfinite(values).all(), "Incomplete frozen trade pairs"
    assert ((t>=START) & (t<END) & np.isin(t%DAY,[DAY//3,2*DAY//3])).all()
    days = ((t-START)//DAY).astype(int)
    table = intervals.set_index("metric",verify_integrity=True)
    assert set(table.index)==set(METRICS)
    for metric, sample in zip(METRICS, _estimates(values,days)):
        point, valid = sample[0], sample[1:]
        assert len(valid)>0 and table.at[metric,"valid"]==len(valid), metric
        lo,hi = np.quantile(valid,[1/120,119/120])
        actual = table.loc[metric,["point","lo","hi"]].to_numpy(dtype=float)
        np.testing.assert_allclose(actual,[point,lo,hi],atol=1e-8,rtol=0,err_msg=metric)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("trades", type=Path)
    cli.add_argument("intervals", type=Path)
    args = cli.parse_args()
    check(pd.read_csv(args.trades),pd.read_csv(args.intervals))
    print("Verified 195 paired entries and three V21 R7 bootstrap intervals.")
