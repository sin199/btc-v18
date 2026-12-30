"""Independently verify the explanatory conditional comparisons with SciPy and numpy."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.stats import hypergeom

from .common import HERE, ensure, verify, write_json


def reference(block, kind):
    pmf = np.array([1.])
    no_swap = constant = 0
    for _, frame in block.groupby(["month", "Control"]):
        frame = frame.sort_values("d")
        hit = (frame.Control == frame.side).astype(int).to_numpy()
        choose = (frame.Agree != 0).astype(int).to_numpy()
        n, k = len(hit), int(choose.sum())
        if k == n:
            no_swap += k
        if kind == "random":
            counts = hypergeom.pmf(np.arange(k+1), n, int(hit.sum()), k)
        else:
            z = np.array([int(choose @ np.roll(hit, offset)) for offset in range(n)])
            counts = np.bincount(z, minlength=k+1)/n
        if np.count_nonzero(counts) == 1:
            constant += k
        pmf = np.convolve(pmf, counts)
    selected = block[block.Agree != 0]
    successes = int((selected.Control == selected.side).sum())
    expected = np.arange(len(pmf)) @ pmf
    ensure(abs(pmf.sum()-1) < 1e-10, "PMF")
    return dict(pool=len(block), selected=len(selected), unmovable=no_swap, constant=constant,
                changed=int((selected.Agree != selected.Control).sum()), control_correct=successes,
                flow_correct=int((selected.Agree == selected.side).sum()), expected=expected,
                excess=successes-expected, observed_rate=successes/len(selected),
                reference_rate=expected/len(selected), tail=pmf[successes:].sum())


def run(out):
    verify("SUBSET_CODE", "SUBSET_RESULT", "RESULT", "LOCK")
    paths = pd.read_csv(HERE/"results/paths.csv.gz").query("minutes in [2,5]")
    windows = pd.read_csv(HERE/"results/monthly.csv").query("method == 'Agree' and side == 'all'")
    matched = pd.read_csv(HERE/"subset/matched.csv")
    omitted = pd.read_csv(HERE/"subset/excluded.csv")
    keys = ["window", "clock", "minutes"]
    ensure(not matched.duplicated(keys+["sample", "kind"]).any() and len(matched) == 32, "matched rows")
    ensure(not omitted.duplicated(keys+["excluded"]).any() and len(omitted) == 72, "sensitivity rows")
    p, error = [], 0.
    cases = paths.groupby(keys)
    for row in matched.itertuples(index=False):
        raw = cases.get_group((row.window, row.clock, row.minutes))
        selected = raw if row.sample == "all" else raw.loc[raw.side != 0]
        expected = reference(selected, row.kind)
        p.append(expected["tail"])
        error = max(error, *(abs(val-getattr(row, key)) for key, val in expected.items()))
    order = np.argsort(p)
    adjusted = np.clip(np.maximum.accumulate(np.array(p)[order]*np.arange(32, 0, -1)), 0, 1)
    error = max(error, np.max(abs(adjusted-matched.holm.to_numpy()[order])))
    cells = windows.groupby(keys)
    for r in omitted.itertuples(index=False):
        frame = cells.get_group((r.window, r.clock, r.minutes))
        keep = frame.loc[frame.month != r.excluded]
        skipped = frame.loc[frame.month == r.excluded].sent.item()
        n, enrol, right = (int(keep[k].sum()) for k in ("sent", "resolved", "first_right"))
        ensure((r.largest, r.removed, r.sent, r.resolved, r.correct) ==
               (int(skipped == frame.sent.max()), skipped, n, enrol, right), "monthly effect")
        error = max(error, abs(r.rate-right/enrol), abs(r.per_sent-right/n))
    ensure(error <= 1e-10, "subset mismatch")
    doc = dict(conditional=len(matched), excluded=len(omitted), max_diff=float(error), errors=0)
    write_json(out, doc)
    print(doc)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
