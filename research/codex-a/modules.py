"""A01 inputs. Keep target generation and rule execution separate."""
import os
import sys
from pathlib import Path

for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[name] = "1"
HERE = Path(__file__).resolve().parent
B = HERE.parent / "codex-b"
sys.path.insert(0, str(B))

import numpy as np
import pandas as pd
from run import fold_slices
import models
import features
import evaluate as ev

D = features.D
DAYS = (275, 305, 335)


def build(venue):
    bars = features.load(venue)
    future, targets, events = ev.targets(bars)
    x, trend, volatility, micro = features.matrices(venue, bars)
    price = x["price"]
    pressure = x["flow"][:, price.shape[1]:]
    assert pressure.shape[1] == 6
    mask = np.isfinite(price).all(axis=1) & micro
    past = pd.read_csv(B / "results/alerts.csv")
    past = past[past.venue == venue]
    old = pd.read_csv(HERE / "legacy.csv")
    old = old[old.venue == venue]
    parts, folds = [], []
    for day in DAYS:
        train, cal, test = fold_slices(day, mask)
        assert len(test) == 30 * D - 12
        assert train[-1] + 12 < cal[0] and cal[-1] + 12 < test[0]
        e = models.events(price, targets, train, np.r_[cal, test])
        threshold = float(np.quantile(e[:len(cal)].max(axis=1), 0.98))
        test_e = e[len(cal):]
        d = models.direction(price, future, train, test)
        f = models.direction(pressure, future, train, test)
        assert np.isfinite(np.c_[d, f, test_e]).all()
        frame = pd.DataFrame(dict(i=test, fold=day, up=test_e[:,0], down=test_e[:,1],
                                  cut=threshold, direction=d[:,0], pressure=f[:,0],
                                  D=np.sign(d[:,0]-d[:,1]).astype(int),
                                  F=np.sign(f[:,0]-f[:,1]).astype(int),
                                  E=models.choose(test_e, threshold)))
        parts.append(frame)
        folds.append(dict(venue=venue, fold=day, train=len(train), cal=len(cal), test=len(test),
                          train_end=train[-1]+12, cal_start=cal[0], cal_end=cal[-1]+12,
                          test_start=test[0], test_end=test[-1]+12, cut=threshold))
    trace = pd.concat(parts, ignore_index=True)
    trace.insert(0, "venue", venue)
    for key, records in [
        ("P", past.query('scope=="year_last90" and method=="R15_Price"')),
        ("B", past.query('scope=="micro" and method=="flow_event"')),
        ("V15", old[old.model=="V15"]),
        ("V17", old[old.model=="V17"]),
    ]:
        assert records.i.is_unique
        trace[key] = trace.i.map(records.set_index("i").side).fillna(0).astype(int)
        if key in ("P","B"):
            assert (trace[key]!=0).sum()==len(records)
    if venue=="bn":
        # Include changes in quarantined intervals before aligning by time.
        state = old[old.model=="V16"].set_index("i").side.sort_index()
        trace["V16"] = state.reindex(trace.i, method="ffill").to_numpy()
        assert trace.V16.notna().all()
    else:
        trace["V16"] = np.nan
    events = pd.concat([ev.events_in_range(events, day, day+30) for day in DAYS], ignore_index=True)
    return bars, events, trace, folds
