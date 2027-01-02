"""LC11N score the sealed forecast at the same quotes as the hourly trial."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import WAVES, CUT, DAY, source, save, check
from score import coverage, count, MONTHS, SIDES, LAGS
from transfer import verify


def paired(series):
    # Same draw dates as the primary study, including days with no calls.
    days = (CUT[-1]-CUT[4])//DAY
    starts = np.random.default_rng(2411).integers(days, size=(10000, 105))
    rates = {}
    for key, (times, hits) in series.items():
        date = (times-CUT[4])//DAY
        table = np.stack([np.bincount(g, minlength=days) for g in (date, date[hits])], axis=1)
        pad = np.vstack([table, table[:6]])
        c = np.vstack([np.zeros((1, 2), int), pad.cumsum(axis=0)])
        blocks = (c[7:]-c[:-7])[starts[:, :-1]].sum(axis=1)
        last = starts[:, -1]
        den, num = (blocks+c[last+2]-c[last]).T
        rates[key] = np.r_[hits.mean(), np.divide(num, den, out=np.full(len(den), np.nan), where=den > 0)]
    for name, base in (("N", 0), ("N-V", rates["V"]), ("N-P", rates["P"]), ("N-K", rates["K"])):
        diff = rates["N"]-base
        draws = diff[1:][np.isfinite(diff[1:])]
        lo, hi = np.quantile(draws, [.025, .975])
        yield dict(contrast=name, estimate=diff[0], lo=lo, hi=hi, empty=len(starts)-len(draws))


def main(arc, out, dest):
    check(out.name == "out" and dest.name == "native" and out.parent == dest.parent, "layout")
    for name in ("LOCK", "RESULTS", "NATIVE-LOCK"):
        verify(out.parent, name+".sha256")
    lock = pd.read_csv(out/"locked.csv")
    obs = pd.read_csv(out/"quotes.csv", float_precision="round_trip")
    pred = pd.read_csv(dest/"predictions.csv")
    h = lock[lock.pool == "H"].set_index("t")
    k = lock[lock.pool == "K"].set_index("t")
    check(np.array_equal(pred.t, h.index), "time mismatch")
    n = pred[pred.send == 1].set_index("t")
    check(n.direction.isin([-1, 1]).all(), "non-signed prediction")
    series = {"N": n.direction, "V": h.loc[n.index, "V"], "P": h.loc[n.index, "P"], "K": k.P}
    wave = pd.read_csv(source(arc, WAVES))
    wave = wave[(wave.touch >= CUT[4]) & (wave.touch < CUT[-1])]
    tables = {key: [] for key in ("summary", "recent", "monthly", "waves", "intervals", "switch")}
    for lag in LAGS:
        actual = obs[obs.lag == lag].set_index("t", verify_integrity=True)
        samples = {}
        for arm, forecast in series.items():
            times, sign = forecast.index.to_numpy(), forecast.to_numpy()
            q = {key: v.to_numpy() for key, v in actual.loc[times].items()}
            win = q["actual"] == sign
            samples[arm] = times, win
            for side in SIDES:
                use = sign == side if side else np.ones(len(times), bool)
                for title, mask in (("summary", use), ("recent", use & (times >= CUT[10]))):
                    tables[title].append(dict(arm=arm, lag=lag, side=side, **count(q, sign, mask)))
            month = pd.to_datetime(times, unit="ms", utc=True).strftime("%Y-%m")
            for label in MONTHS.strftime("%Y-%m"):
                mask = month == label
                tables["monthly"].append(dict(arm=arm, lag=lag, month=label,
                                              longs=(sign[mask] > 0).sum(), **count(q, sign, mask)))
            for row in coverage(times, sign, lag, wave):
                tables["waves"].append(dict(arm=arm, lag=lag, **row))
            if arm in "VP":
                new = samples["N"][1]
                tables["switch"].append(dict(lag=lag, versus=arm, flip=(sign != n.direction).sum(),
                                             fixed=(new & ~win).sum(), spoiled=(~new & win).sum()))
        for row in paired(samples):
            tables["intervals"].append(dict(lag=lag, **row))
    for key, rows in tables.items():
        save(pd.DataFrame(rows), dest, key)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
