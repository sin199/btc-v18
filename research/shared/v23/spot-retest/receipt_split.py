"""Post-hoc check of where the 20 bp move happened. No change to issued calls."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import CUT, M, EPOCH, FIRST, bars, check, source, save
from score import ARMS, locked


def recheck(bars_dir, arc, out):
    tape = bars(bars_dir, "perp")[(CUT[0]-EPOCH)//M:]
    with np.load(source(arc, FIRST), allow_pickle=False) as prices:
        flags = prices["suspect"]
    paths = pd.read_csv(out / "paths.csv", float_precision="round_trip")
    q = locked(out)
    rows = paths.merge(q, on=["t", "side"], validate="many_to_one")
    status = []
    for row in rows.itertuples():
        start = (row.t-CUT[0])//M
        end = start + row.lag
        ref = int(tape[start-1, 3])
        if (not row.entry or flags[start-1:end].any() or
                (tape[start-1:end, 4] <= 0).any()):
            status.append("unknown")
            continue
        state = "intact"
        # Include only the actual receipt quote at the right boundary, never
        # the as-yet-unobserved high/low of the receipt minute.
        for i in range(start, end+1):
            hi, lo = tape[i, 1:3] if i < end else (row.entry, row.entry)
            up, dn = hi*500 >= ref*501, lo*500 <= ref*499
            if up or dn:
                if up and dn:
                    state = "both"
                else:
                    state = "same" if up == (row.side == 1) else "opposite"
                break
        status.append(state)
    rows["pre"] = status
    check((rows.pre.eq("intact") == rows.fresh).all(), "freshness mismatch")
    results = []
    for arm in ARMS:
        for lag in (2, 5):
            selected = rows[(rows[arm] == 1) & (rows.lag == lag)]
            for side in (0, 1, -1):
                group = selected if not side else selected[selected.side == side]
                for state in ("intact", "same", "opposite", "both", "unknown"):
                    u = group[group.pre == state]
                    results.append(dict(model=arm, lag=lag, side=side, pre=state, n=len(u),
                                        hits=u.hit.sum(), strict=u.strict.sum(),
                                        net14=u.net14.mean(), net30=u.net30.mean()))
    save(pd.DataFrame(results), out, "receipt_split")


if __name__ == "__main__":
    recheck(*map(Path, sys.argv[1:]))
