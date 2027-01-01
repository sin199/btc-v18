"""Recheck archived public Binance 1m zip bytes and every LC07 candidate history."""
import hashlib
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd

from data import EPOCH, M, bars, check


def month_rows(zip_root, market, month):
    item = f"{market}-{month}.zip"
    path = zip_root/item
    filename = f"BTCUSDT-1m-{month}.zip"
    expected, remote_name = (zip_root/(item+".CHECKSUM")).read_text().strip().split()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    check(expected == digest and remote_name == filename, "digest "+item)
    with ZipFile(path) as z:
        check(z.namelist() == [filename[:-4]+".csv"], "member "+item)
        with z.open(z.namelist()[0]) as f:
            raw = pd.read_csv(f, header=None, skiprows=int(market == "perp"),
                              usecols=[0, 1, 2, 3, 4, 5, 8, 9], float_precision="round_trip")
    times = raw[0].to_numpy()
    unit = 1000 if (market == "spot" and month >= "2025-01") else 1
    check(np.issubdtype(times.dtype, np.integer) and (times % (unit*M) == 0).all(),
          "timestamp "+item)
    ix = (times//unit-EPOCH)//M
    check((np.diff(ix) > 0).all(), "duplicate or reordered minute "+item)
    vol = 1000 if market == "perp" else 100000000
    scaled = raw[[1, 2, 3, 4, 5, 9, 8]].to_numpy()*[100, 100, 100, 100, vol, vol, 1]
    whole = np.rint(scaled)
    check(np.isfinite(scaled).all() and np.max(np.abs(whole-scaled)) < .001, "precision "+item)
    prefix = "futures/um" if market == "perp" else "spot"
    url = f"https://data.binance.vision/data/{prefix}/monthly/klines/BTCUSDT/1m/{filename}"
    return ix, whole.astype(np.int64), digest, url


def main(folder, zip_root, dest):
    clock = Path(__file__).resolve().parent/"source/lc05_calls.csv"
    check(hashlib.sha256(clock.read_bytes()).hexdigest() ==
          "68c295a6bdd7e64565ecd46d2540afc15f4f0da2b3a1934516e3e1fd09059cad", "clock")
    times = pd.read_csv(clock, usecols=["t"]).t.to_numpy()
    needed = np.unique((times[:, None]-EPOCH)//M-np.arange(1, 66))
    check(len(needed) == 776010, "required minutes")
    dates = pd.date_range("2024-11-01", "2026-12-01", freq="MS", tz="UTC")
    rows = []
    for market in ("perp", "spot"):
        tape = bars(folder, market)
        covered = 0
        for a, b in zip(dates, dates[1:]):
            start, stop = ((d.value//1000000-EPOCH)//M for d in (a, b))
            month = a.strftime("%Y-%m")
            ix, raw, digest, url = month_rows(zip_root, market, month)
            check(start <= ix.min() and ix.max() < stop, "month "+month)
            required = needed[(needed >= start) & (needed < stop)]
            pos = np.searchsorted(ix, required)
            check((pos < len(ix)).all() and np.array_equal(ix[pos], required), "missing "+month)
            diff = raw[pos] != tape[required]
            check(not diff.any(), f"{market} {month} mismatches {diff.sum(axis=0)}")
            covered += len(required)
            rows.append(dict(market=market, month=month, archive_rows=len(ix),
                             checked=len(required), mismatches=diff.sum(), sha256=digest, url=url))
        check(covered == len(needed), "incomplete history")
    pd.DataFrame(rows).to_csv(dest, mode="x", index=False, lineterminator="\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
