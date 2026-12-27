"""Decode the registered UTC grid without relying on file order or filling any gap."""
import csv
from datetime import datetime, timezone
from io import TextIOWrapper
import numpy as np
import pandas as pd
from zipfile import ZipFile

from near.inputs import MIN, DAY, utc
from premium.files import END, START, check, csv as write_csv, dump
from first_move.train import candles
from .source import DAYS, archives

STEP = 5 * MIN
ORIGIN = utc(DAYS[0])
HEADER = ("create_time symbol sum_open_interest sum_open_interest_value "
          "count_toptrader_long_short_ratio sum_toptrader_long_short_ratio "
          "count_long_short_ratio sum_taker_long_short_vol_ratio").split()


def decode(day, rows):
    check(next(rows) == HEADER, "header " + day)
    base = utc(day)
    data = np.full((288, 5), np.nan)
    counts = np.zeros(288, dtype=int)
    inversions, last, bad = 0, -1, 0
    for line in rows:
        check(len(line) == 8 and line[1] == "BTCUSDT", "bad record " + day)
        at = datetime.fromisoformat(line[0])
        check(at.tzinfo is None and not at.microsecond, "timestamp " + line[0])
        offset = int(at.replace(tzinfo=timezone.utc).timestamp()) * 1000 - base
        check(0 <= offset < DAY and offset % STEP == 0, "grid " + line[0])
        i = offset // STEP
        inversions += i < last
        last = i
        counts[i] += 1
        # Only the four registered variables control validity. Column 7 is for diagnostics.
        values = np.array([float(line[j] or "nan") for j in (2, 4, 5, 6, 7)])
        if not (np.isfinite(values[:4]) & (values[:4] > 0)).all():
            bad += 1
            values[:4] = np.nan
        data[i] = values
    data[counts != 1] = np.nan
    return data, [day, int(counts.sum()), int(inversions), int((counts == 0).sum()),
                  int((counts > 1).sum()), bad, int(np.isfinite(data[:, 0]).sum())]


def read(cache):
    packages = dict(archives(cache))
    series = np.full((len(DAYS) * 288, 5), np.nan)
    stats = []
    for i, day in enumerate(DAYS):
        if day not in packages:
            stats.append([day, 0, 0, 288, 0, 0, 0])
            continue
        with ZipFile(packages[day]) as z, z.open(z.namelist()[0]) as f:
            block, counts = decode(day, csv.reader(TextIOWrapper(f, encoding="ascii")))
        series[288*i:288*(i+1)] = block
        stats.append(counts)
    check(ORIGIN + STEP * len(series) == END, "boundaries")
    return series, pd.DataFrame(stats, columns="day rows inversions missing duplicates invalid valid".split())


def alignment(ratio, bars):
    """Diagnostic only. Never used in the model. Compare a full 5-min interval on either side."""
    start = (ORIGIN - START) // MIN
    a = bars[start-5:, 4:].reshape(-1, 5, 2).sum(axis=1)
    total, buy = a[:, 0], a[:, 1]
    obs = np.isfinite(ratio) & (ratio > 0)
    keep = obs & (buy[:-1] > 0) & (buy[1:] > 0) & (total[:-1] > buy[:-1]) & (total[1:] > buy[1:])
    r = np.divide(buy, total-buy, out=np.zeros(len(buy)), where=total>buy)
    left = np.abs(r[:-1][keep] - ratio[keep])
    right = np.abs(r[1:][keep] - ratio[keep])
    return dict(comparable=int(keep.sum()), prior_closer=int(sum(left < right)),
                following_closer=int(sum(right < left)), equal=int(sum(right == left)),
                prior_within_1e_6=int(sum(left <= 1e-6)), following_within_1e_6=int(sum(right <= 1e-6)),
                median_abs_prior=float(np.median(left)), median_abs_following=float(np.median(right)))


def audit(cache, market, output):
    output.mkdir()
    raw, report = read(cache)
    write_csv(report, output / "days.csv")
    stats = {k: int(report[k].sum()) for k in report.columns[1:]}
    stats.update(days=len(report), unordered=int(report.inversions.gt(0).sum()),
                 expected=len(raw), with_gap=int(report.missing.gt(0).sum()))
    check(stats["expected"] == stats["days"] * 288, "extent")
    stats["taker_time"] = alignment(raw[:, 4], candles(market))
    dump(stats, output / "coverage.json")
    print(stats)


if __name__ == "__main__":
    from pathlib import Path
    import sys
    audit(*map(Path, sys.argv[1:]))
