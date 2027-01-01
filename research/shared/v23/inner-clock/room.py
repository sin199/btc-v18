"""LC10 retrospective attribution. No fallback changes the locked decisions."""
import hashlib
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import M, EPOCH, CUT, bars, check, quotes, save
from events import observe
from score import locked, crossed

CATEGORIES = ["unavailable", "incomplete", "no_touch", "ambiguous", "too_soon",
              "split", "faded", "potential"]


def classify(f, s, ms):
    check(f.t.equals(s.t), "clock alignment")

    def soon(p):
        i = ((p.t-CUT[0])//M+p.lag+5).to_numpy()
        return (p["first"] < 5) | ((p["first"] == 5) & (ms[i] < p.entry_ms))

    conditions = [
        (f.ready == 0) | (s.ready == 0),
        (f.exit == 0) | (s.exit == 0) | (f["first"] == -2) | (s["first"] == -2),
        (f["first"] == -1) | (s["first"] == -1),
        (f.touch == 0) | (s.touch == 0),
        soon(f) | soon(s),
        f.touch != s.touch,
        (f.actual != f.touch) | (s.actual != s.touch),
    ]
    return np.select(conditions, CATEGORIES[:-1], default=CATEGORIES[-1])


def best(freq, k):
    # LC09: each single hit contributes to only one of the two columns.
    both, fast, slow, _ = freq
    if k > sum(freq):
        return -1
    return min(k, both+fast, both+slow, (k+both)//2)


def bounds(name, entered, a, b):
    kinds = (2*a.astype(int)+b.astype(int))[entered]
    n = len(kinds)
    freq = tuple(int(x) for x in np.bincount(kinds, minlength=4)[::-1])
    max70 = max(k for k in range(n+1) if best(freq, k)*10 >= k*7)
    return dict(model=name, ready=n, both=freq[0], fast_only=freq[1], slow_only=freq[2],
                neither=freq[3], best480=best(freq, 480), max70=max70)


def count(name, side, f, s, ms):
    codes = classify(f, s, ms)
    potential = codes == "potential"
    up, down = potential & (f.touch == 1), potential & (f.touch == -1)
    correct = potential & (side == f.touch)
    strict = (f.strict_side != 0) & (f.strict_side == s.strict_side)
    joint = (f.usable_side != 0) & (f.usable_side == s.usable_side)
    check(np.array_equal(potential, joint), "unexplained event")
    tally = {c: int((codes == c).sum()) for c in CATEGORIES}
    result = dict(model=name, n=len(side), **tally, up=up.sum(), down=down.sum(),
                  realized=correct.sum(), up_hit=(correct & up).sum(),
                  down_hit=(correct & down).sum(), missed=potential.sum()-correct.sum(),
                  fresh_both=((f.fresh == 1) & (s.fresh == 1)).sum(),
                  loose_potential=strict.sum(), loose_realized=(strict & (side == f.strict_side)).sum())
    return result, bounds(name, codes != "unavailable", side == f.actual, side == s.actual)


def main(folder, arc, out, dest):
    q = locked(out)
    manifest = Path(__file__).resolve().with_name("RESULTS.sha256").read_text().splitlines()
    digest = hashlib.sha256((out/"paths.csv").read_bytes()).hexdigest()
    check(digest+"  out/paths.csv" in manifest, "path fingerprint")
    original = pd.read_csv(out/"paths.csv")
    perp = bars(folder, "perp")
    tape = perp[(CUT[0]-EPOCH)//M-1:]
    market = quotes(arc, perp)
    totals, limits = [], []
    for name, u in crossed(q).groupby("model"):
        t = u.merge(q[["t", "H", "L"]], on="t", validate="one_to_one")
        f, s = (observe(t, lag, tape, market) for lag in (2, 5))
        result, ceiling = count(name, t.side, f, s, market[1])
        before = original[(original.model == name) & (original.lag == 2)]
        check(before.joint.sum() == result["realized"] and len(before) == result["n"], "joint")
        totals.append(result)
        limits.append(ceiling)
    dest.mkdir()
    save(pd.DataFrame(totals), dest, "room")
    save(pd.DataFrame(limits), dest, "bounds")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
