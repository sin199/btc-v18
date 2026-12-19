"""Independently reproduce the R10 primary intervals from the sparse ledger."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

HISTORY = 1640995200000  # 2022-01-01 UTC
END = 1797379200000      # 2026-12-16 UTC, exclusive
HOUR = 3_600_000
DAY = 24*HOUR
METRICS = ("mean110", "vs_late", "vs_early")


def daily_totals(ledger):
    # Materialize even the opportunities without a short trend on either clock.
    n = (END-HISTORY)//DAY
    times = [t+h*HOUR for t in range(HISTORY,END,DAY) for h in (8,16)
             if t+(h+12)*HOUR <= END]
    g = ledger.loc[(ledger.period=="main") & (ledger.venue=="bn")
                   & (ledger.side==-1) & (ledger.window=="open")]
    if g.t.duplicated().any() or not g.t.isin(times).all():
        raise ValueError("Duplicate or unscheduled primary decision")
    if not g[["s110","s000"]].isin([True,False]).all().all():
        raise ValueError("Missing or invalid selection flags")
    records = {r.t:r for r in g.itertuples()}
    # Sum of candidate returns, two paired differences, fills and eligible slots.
    daily = np.zeros((n,5))
    for t in times:
        day = (t-HISTORY)//DAY
        r = records.get(t)
        if r is not None and (r.s110 or r.s000):
            if r.late_status!="fill" or not np.isfinite(r.late_funded):
                continue
            if r.s000 and (r.early_status!="fill" or not np.isfinite(r.early_funded)):
                continue
            new = r.late_funded if r.s110 else 0.
            old_late = r.late_funded if r.s000 else 0.
            old_early = r.early_funded if r.s000 else 0.
            daily[day,:4] += (new,new-old_late,new-old_early,r.s110)
        daily[day,4] += 1
    return daily


def statistics(ledger):
    daily = daily_totals(ledger)
    n = len(daily)

    def ratios(totals):
        new,late,early,fills,slots = totals
        return (new/fills if fills else np.nan, late/slots if slots else np.nan,
                early/slots if slots else np.nan)

    point = ratios(daily.sum(axis=0))
    starts = np.random.default_rng(2110).integers(n,size=(10000,(n+27)//28))
    draws = np.empty((len(starts),3))
    offsets = np.arange(28)
    for k,row in enumerate(starts):
        # Expand individual calendar days, wrapping within each block.
        days = ((row[:,None]+offsets)%n).ravel()[:n]
        draws[k] = ratios(np.bincount(days,minlength=n) @ daily)
    rows = []
    for j,name in enumerate(METRICS):
        valid = draws[np.isfinite(draws[:,j]),j]
        lo,hi = np.quantile(valid,[1/120,119/120]) if len(valid) else (np.nan,np.nan)
        rows.append(dict(metric=name,estimate=point[j],valid=len(valid),lo=lo,hi=hi))
    return pd.DataFrame(rows).set_index("metric")


def check(folder):
    actual = statistics(pd.read_csv(folder/"ledger.csv.gz",float_precision="round_trip"))
    ref = pd.read_csv(folder/"ci.csv",float_precision="round_trip")
    ref = ref.set_index("metric",verify_integrity=True).loc[list(METRICS)]
    np.testing.assert_array_equal(actual.valid,ref.valid)
    cols = ["estimate","lo","hi"]
    np.testing.assert_allclose(actual[cols],ref[cols],atol=1e-8,rtol=0,equal_nan=True)
    print("Independent circular day-block intervals verified:", ", ".join(METRICS))


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("results",type=Path)
    check(cli.parse_args().results)
