"""Check historical holes from different request boundaries. Never revise the primary inputs."""
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd

from .common import verify, positions, check, save, write_json
from .history import request, decode, Page, SIDES, START, END, M


def gaps(m):
    bad = np.any(m < 0, axis=1)
    edges = np.flatnonzero(np.diff(np.r_[0, bad, 0]))
    return [tuple(row) for row in edges.reshape(-1, 2).tolist()]


def segments(m):
    holes = gaps(m)
    top = sorted(holes, key=lambda pair: (pair[0]-pair[1], pair[0]))[:10]
    for first, stop in sorted(set(holes[:3]+top)):
        for pos in range(first, stop, 7200):
            left = max(0, pos-30)
            right = min(len(m), min(stop, pos+7200)+30)
            for side in SIDES:
                yield Page(side, START+left*M, START+right*M), first, stop


def probe(cache, source, output):
    verify("MARKET")
    grid = positions(source)
    cache.mkdir(parents=True, exist_ok=True)
    results = []
    for p, begin, end in segments(grid):
        check(START <= p.start < p.end <= END, "outside scope")
        path = cache/(p.name.removesuffix(".json")+f"-{p.end}.json")
        if path.exists():
            values = path.read_bytes()
        else:
            time.sleep(4.25)
            values = request(p.url)
        fresh, stats = decode(p, values)
        if not path.exists():
            path.write_bytes(values)
        old = grid[(p.start-START)//M:(p.end-START)//M, SIDES.index(p.side)]
        both = (old >= 0) & (fresh >= 0)
        results.append(dict(hole_start=START+begin*M, hole_end=START+end*M, **stats,
                            same=int((both & (old == fresh)).sum()), revised=int((both & (old != fresh)).sum()),
                            restored=int(((old < 0) & (fresh >= 0)).sum()),
                            lost=int(((old >= 0) & (fresh < 0)).sum()),
                            absent=int(((old < 0) & (fresh < 0)).sum())))
    frame = pd.DataFrame(results)
    output.mkdir()
    save(frame, output/"overlaps.csv")
    totals = {k: int(frame[k].sum()) for k in ("same", "revised", "restored", "lost", "absent")}
    check(sum(totals.values()) == int(((frame.end-frame.start)//M).sum()), "all records")
    facts = dict(intervals=len(gaps(grid)), examined=frame.hole_start.nunique(),
                 queries=len(frame), **totals)
    write_json(output/"check.json", facts)
    print(facts)


if __name__ == "__main__":
    probe(*map(Path, sys.argv[1:]))
