"""Freeze public candles for the pre-registered newly collected historical interval."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import time

import pandas as pd
import numpy as np

import baselines
from feeds import _fetch, _integer, _positive, _require, SYMBOL
import v23q as q


def collect(venue, folder):
    if time.time_ns()//1_000_000 <= q.NEW_END + q.STEP:
        raise ValueError("fixed interval is not closed yet")
    start, end = q.NEW_START-288*q.STEP, q.NEW_END
    rows = []
    requests = []
    while end >= start:
        n = min(100, (end-start)//q.STEP + 1)
        if venue == "okx":
            path = "market/history-candles"
            params = dict(instId=SYMBOL[venue], bar="5m", after=end, limit=n)
        else:
            path = "v1/klines"
            params = dict(symbol=SYMBOL[venue], interval="5m", endTime=end-1, limit=n)
        result, received = _fetch(venue, path, **params)
        _require(isinstance(result, list) and len(result) == n, "missing candle page")
        requests.append(dict(path=path, params=params, received=received, items=result))
        for r in result:
            t = _integer(r[0]) + q.STEP
            _require((r[8] == "1") if venue == "okx" else (_integer(r[6]) == t-1),
                     "unclosed or malformed candle")
            volume = _positive(r[6 if venue == "okx" else 5])
            average = _positive(r[7])/volume
            row = [t, *map(_positive, r[1:5]), volume]
            _require(row[3]-.01 <= average <= row[2]+.01, "candle quote volume mismatch")
            rows.append(row)
        end -= n*q.STEP
    frame = pd.DataFrame(sorted(rows), columns=q.COLS)
    q.validate(frame)
    np.testing.assert_array_equal(frame.t, np.arange(start, q.NEW_END+q.STEP, q.STEP))
    q.save(folder/(venue+"-responses.json"), requests)
    frame.to_csv(folder/(venue+".csv"), index=False, mode="x")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=q.Path)
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=False)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda venue: collect(venue, args.folder), q.VENUES))
    q.save(args.folder/"lock.json", {p.name:q.digest(p) for p in args.folder.iterdir()})
