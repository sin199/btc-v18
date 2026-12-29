"""Read public USD margin position snapshots, failing closed on unexpected page content."""
import argparse
import csv
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import time

import numpy as np

M = 60_000
START = 1638316800000
END = 1796083200000
SIZE = (END - START) // M
UNIT = 100_000_000
WIDTH = 9600
SIDES = ("long", "short")
BASE = "https://api-pub.bitfinex.com/v2/stats1/pos.size:1m:tBTCUSD:"
HERE = Path(__file__).resolve().parent


def check(ok, label):
    if not ok:
        raise ValueError(label)


def digest(b):
    return sha256(b).hexdigest()


def write_json(path, obj):
    with path.open("x") as f:
        json.dump(obj, f, allow_nan=False, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")


@dataclass(frozen=True)
class Page:
    side: str
    start: int
    end: int

    @property
    def url(self):
        return f"{BASE}{self.side}/hist?start={self.start}&end={self.end-1}&limit=10000&sort=1"

    @property
    def name(self):
        return f"{self.side}-{self.start}.json"


def pages():
    for begin in range(START, END, WIDTH * M):
        for side in SIDES:
            yield Page(side, begin, min(begin + WIDTH*M, END))


def decode(page, raw):
    rows = json.loads(raw, parse_float=Decimal)
    n = (page.end - page.start) // M
    check(isinstance(rows, list) and len(rows) <= n, "row count")
    a = np.full(n, -1, dtype="<i8")
    old = page.start - 1
    rounded = 0
    for row in rows:
        check(isinstance(row, list) and len(row) == 2, "stat shape")
        t, v = row
        check(type(t) is int and old < t < page.end and t % M == 0, ("stamp", page.name, t))
        check(type(v) in (int, Decimal) and 0 <= v < 10**8, ("value", page.name, t))
        value = Decimal(v) * UNIT
        integer = value.to_integral_value(rounding=ROUND_HALF_EVEN)
        rounded += int(value != integer)
        a[(t - page.start)//M] = int(integer)
        old = t
    return a, dict(side=page.side, start=page.start, end=page.end, url=page.url,
                   rows=len(rows), gaps=n-len(rows), rounded=rounded, bytes=len(raw),
                   sha256=digest(raw), grid=digest(a.tobytes()))


def request(url):
    # Only GET public snapshots. curl respects Retry-After for rate-limited requests.
    return subprocess.check_output(["curl", "-q", "-fsS", "--retry", "5", "--max-time", "45",
                                    "--retry-max-time", "245", "--max-filesize", "4000000", url])


def mirror(cache, output, pins=None, interval=1.8):
    cache.mkdir(parents=True, exist_ok=True)
    check(not output.exists(), "refuse to replace existing dataset")
    plan = list(pages())
    if pins:
        with pins.open() as f:
            pinned = list(csv.DictReader(f))
        check(len(pinned) == len(plan), "pinned pages")
    grid = np.full((SIZE, 2), -1, dtype="<i8")
    facts = []
    next_at = 0
    for k, page in enumerate(plan):
        dest = cache/page.name
        new = not dest.exists()
        if new:
            time.sleep(max(0, next_at - time.monotonic()))
            next_at = time.monotonic() + max(1.5, interval)
            data = request(page.url)
        else:
            data = dest.read_bytes()
        vector, stats = decode(page, data)
        if pins:
            check(pinned[k] == {x: str(y) for x, y in stats.items()}, ("archive revision", page.name))
        if new:
            part = dest.with_suffix(".part")
            part.write_bytes(data)
            part.replace(dest)
        facts.append(stats)
        i = (page.start - START)//M
        grid[i:i+len(vector), SIDES.index(page.side)] = vector
        if (k+1) % 25 == 0 or k+1 == len(plan):
            print(k+1, len(plan), "rows", sum(x["rows"] for x in facts),
                  "empty minutes by side", sum(x["gaps"] for x in facts), flush=True)
    output.mkdir(parents=True)
    with (output/"pages.csv").open("x", newline="") as f:
        w = csv.DictWriter(f, list(facts[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(facts)
    np.save(output/"positions.npy", grid, allow_pickle=False)
    audit = dict(start=START, exclusive=END, pages=len(plan), minutes=SIZE,
                 grid=digest(grid.tobytes()), missing=(grid < 0).sum(axis=0).tolist(),
                 zero=(grid == 0).sum(axis=0).tolist(), rounded=sum(x["rounded"] for x in facts),
                 observations=sum(x["rows"] for x in facts), bytes=sum(x["bytes"] for x in facts),
                 either_missing=int((grid < 0).any(axis=1).sum()))
    write_json(output/"summary.json", audit)
    print(audit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pins", type=Path)
    parser.add_argument("--interval", type=float, default=1.8)
    a = parser.parse_args()
    mirror(a.cache, a.output, a.pins, a.interval)
