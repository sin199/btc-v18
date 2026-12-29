"""Match a plain CSV replay against compact millisecond tapes, including an interior delay."""
import json
from pathlib import Path
import sys

import numpy as np
from .schedule import HERE, read, check
from .audit_source import restore
from .sample import samples


def run(path):
    blocks = json.loads(path.read_text())
    check([row["d"] for row in blocks] == list(samples()), "sample clock")
    with np.load(HERE/"market/after.npz", allow_pickle=False) as z:
        grid = {int(t): (p, q) for t, p, q in zip(z["d"], restore(z, "entry", ["ms", "price"]),
                                                  restore(z, "end", ["ms", "price"]), strict=True)}
    book = {r["date"]: r["sha256"] for r in read(HERE/"lock/days.csv")}
    pairs = 0
    for record in blocks:
        t = record["d"]
        for src in record["sources"]:
            check(book[src["url"][-14:-4]] == src["checksum"], "public day")
        check(set(record["receipts"]) == {"120000", "234567", "300000"}, "receipts")
        for tick, entry in record["receipts"].items():
            for j, name in enumerate(("entry", "end")):
                lo = int(tick)
                tape = grid[t][j]
                valid = tape[(tape[:, 0] >= lo) & (tape[:, 0] < lo+10000)]
                want = (int(valid[0, 0])+t+1800000*j, int(valid[0, 1])) if len(valid) else (0, 0)
                check((entry[name+"_ms"], entry[name]) == want, name)
            pairs += 1
    print("CSV-to-tape pairs", pairs)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
