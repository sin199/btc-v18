"""Identify the finite set of one-minute bins whose intraminute ordering can matter."""
from collections import defaultdict
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from margin_clock.common import check, M, PRIMARY, save
from ...forecast import HERE, ROOT, verify

P = HERE/"pulse"
Q = P/"precision"
DAY = 1440*M


def select():
    paths = pd.read_csv(P/"timing/paths.csv.gz")
    need = defaultdict(set)
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as grid:
        flags = grid["suspect"]
    for x in paths.itertuples(index=False):
        check(x.d % M == 0 and x.received == x.d+x.minutes*M and x.minutes in (2, 5), "clock")
        if x.state == "unverified":
            for q in range(x.d-M, x.received+31*M, M):
                need[q].add("restore")
        if x.first == 5 and x.before < 0:
            need[x.received+5*M].add("fifth")
        if x.first >= 0 and not x.polarity:
            need[x.received+x.first*M].add("both")
        if x.wave:
            j = (x.anchor-PRIMARY)//M
            if flags[j:j+31].any():
                for q in range(x.anchor, x.anchor+31*M, M):
                    need[q].add("wave_grid")
            if x.touch-x.received in (5*M, 30*M):
                need[x.touch].add("wave_edge")
    df = pd.DataFrame([dict(start=k, date=pd.Timestamp(k, unit="ms", tz="UTC").strftime("%Y-%m-%d"),
                            minute=(k % DAY)//M, tasks="|".join(sorted(v)))
                       for k, v in sorted(need.items())])
    check(len(paths) == 4680 and df.start.min() >= PRIMARY and df.start.max() < 1796083200000, "study")
    return df


def run(path):
    verify("PRECISION")
    rows = select()
    save(rows, path)
    print(rows.tasks.value_counts().to_string())
    days = pd.read_csv(ROOT/"index_gap/rank-days.csv").set_index("date").loc[rows.date.unique()]
    print("days", len(days), "minutes", len(rows), "bytes", days.bytes.sum(), "prints", days.records.sum())


if __name__ == "__main__":
    run(Path(sys.argv[1]))
