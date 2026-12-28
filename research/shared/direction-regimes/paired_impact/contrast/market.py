"""Recover the 249 missing paths, keeping every earlier quote unchanged."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from market import utc
from premium.tape import read as load_day, seconds
from onset_clock.quotes import WIDTH, price, reconcile
from ..base import check, inputs, save, dump, MAIN
from ..independent import verify_files
from .archive import items, new
from .ranking import ROOT, D


def fetch(cache, tape, times):
    # New selections have a one-hour exclusion, so full contiguous 37-minute
    # blocks are obtained by concatenating the scheduled seconds at UTC midnight.
    raw, logs, grid = [], [], []
    for job in items():
        num, meta = load_day(cache, job)
        raw.append(num)
        logs.append(meta)
        grid.append(utc(job[0])//1000 + seconds(job[3]))
    matrix = times[:,None]//1000 + np.arange(WIDTH)
    check(np.array_equal(np.concatenate(grid), matrix.ravel()), "missing or extra seconds")
    days = pd.read_csv(tape)
    pd.testing.assert_frame_equal(pd.DataFrame(logs)[days.columns], days, check_exact=True)
    return np.concatenate(raw).reshape(len(times), WIDTH, 14), days


def run(cache, tape, source, dest):
    verify_files(D, "MARKET")
    p, _ = inputs(source)
    times = np.array(new(), dtype=np.int64)
    x, days = fetch(cache, tape, times)
    quality, daily, issues = reconcile(times, x, p, days)
    q = pd.concat([price(times, x, quality.prior_close.to_numpy(), k) for k in MAIN])
    wanted = pd.read_csv(ROOT/"locked/roster.csv").t
    old = pd.read_csv(D/"market/quotes.csv.gz")
    earlier = old[old.t.isin(wanted) & old.lag.isin(MAIN)]
    flags = pd.read_csv(D/"market/quality.csv.gz")
    absent = (q.entry == 0) | (q.end == 0)
    quality["missing"] = quality.t.isin(q.loc[absent,"t"]).astype(int)
    cols = ["day_difference","last_day_difference","mismatches","missing"]
    quality["flag"] = quality[cols].ne(0).any(axis=1).astype(int)
    joined = pd.concat([flags[flags.t.isin(wanted)], quality]).sort_values("t", ignore_index=True)
    quotes = pd.concat([earlier,q]).sort_values(["t","lag"], ignore_index=True)
    check(joined.t.equals(wanted) and quotes.groupby("t").size().eq(2).all()
          and not quotes.duplicated(["t","lag"]).any() and set(quotes.t) == set(wanted), "union")
    report = dict(times=len(wanted), original=len(earlier)//2, added=len(times), days=len(days),
                  bytes=int(days.bytes.sum()), raw=int(days.records.sum()), used=int(days.selected.sum()),
                  seconds=int(days.seconds.sum()), minute_differences=len(issues),
                  added_missing=int(absent.sum()), added_flagged=int(quality.flag.sum()),
                  trigger_differences=int(quality.trigger_mismatch.sum()), pairs=len(quotes))
    dest.mkdir(exist_ok=False, parents=True)
    for name, table in [("quotes.csv.gz",quotes),("quality.csv.gz",joined),
                        ("day.csv",daily),("mismatch.csv",issues)]:
        save(table, dest/name)
    dump(report, dest/"facts.json")
    print(report)


if __name__ == "__main__":
    run(*map(Path,sys.argv[1:]))
