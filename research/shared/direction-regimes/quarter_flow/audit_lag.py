"""Reconstruct each retained or lost slot by 673 direct, non-overlapping flow totals."""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd
from scipy.special import expit

from .audit_source import require, fixed, S, M, HERE, write
from .audit_market import agree
from .audit_predict import vector
from .source import ROLLS, schedule, bounds, parse, BAD


def value(x, j):
    history = x[j-10095:j]
    require(len(history) == 10095 and (history != BAD).all(), "complete history")
    values = history.reshape(673, 15).sum(axis=1)
    square = sum(int(y)**2 for y in values[:-1])
    return fixed(int(values[-1]), square)


def validate_scores(shifts):
    stats = pd.read_csv(HERE/"lag/score.csv")
    path = pd.read_csv(HERE/"exact/times.csv.gz").query("clock == 'Q'")
    org = pd.read_csv(HERE/"results/joined.csv.gz").query("clock == 'Q' and minutes in (2,5)")
    check = org.merge(path[["d", "minutes", "covered", "strict_exact", "enrolled", "first_right"]],
                      on=["d", "minutes"], validate="1:1")
    expected = 0
    for s in stats.itertuples():
        allowed = shifts[shifts.lag_input == s.lag_input]
        keep = (allowed.status == "same") == (s.group == "confirmed")
        rows = check[(check.window == s.window) & (check.minutes == s.minutes) & check.d.isin(allowed.d[keep])]
        if s.side != "all":
            rows = rows[rows.First == (1 if s.side == "long" else -1)]
        else:
            expected += len(rows)
        require((s.n, s.end_ok, s.covered, s.extended, s.hits_exact, s.resolved_exact) ==
                (len(rows), (rows.actual == rows.First).sum(), rows.covered.sum(), rows.strict_exact.sum(),
                 rows.first_right.sum(), rows.enrolled.sum()), "conditional statistics")
        for cost in (7, 15):
            net = (rows.move-rows.fee)*rows.First-cost*(rows.end/rows.entry+1)
            require(agree(net.mean(), getattr(s, "net"+str(cost))), "cost")
    require(expected == len(shifts)*2, "no lost observations")
    return len(stats)


def run(quarters, bars, grid, dest):
    data = np.load(grid/"grid.npy", mmap_mode="r", allow_pickle=False)
    p = np.load(bars/"perp.npy", mmap_mode="r", allow_pickle=False)
    prior = data[data[:, -1] == 1, :]
    specs = json.loads((HERE/"lock/models.json").read_text())["blocks"]
    by_start = {row["start"]: row["fits"]["First"] for row in specs}
    calls = pd.read_csv(HERE/"lock/calls.csv").query("clock == 'Q'").sort_values("d")
    shifts = pd.read_csv(HERE/"lag/inputs.csv.gz")
    for k in (0, 1, 5):
        m = shifts[shifts.lag_input == k]
        require(np.array_equal(m[["d", "First", "block"]], calls[["d", "First", "block"]]), "all slots")
    seen = 0
    for roll in ROLLS:
        start = roll.value//10**6
        stop = (roll+pd.DateOffset(months=3)).value//10**6
        rows = shifts[shifts.h.between(start, stop-1)]
        if rows.empty:
            continue
        nums = []
        for venue in ("um", "cm"):
            block = [j for j in schedule() if j.roll == roll and j.market == venue]
            arr = np.concatenate([parse(j, quarters/j.name)[0] for j in block])
            zero = bounds(block[0])[0]
            nums.append([value(arr, (r.h-zero)//M-r.lag_input) for r in rows.itertuples()])
        require(np.array_equal(np.array(nums).T, rows[["u", "c"]]), "quarter bins")
        for row in rows.itertuples():
            h = (row.d-S)//M-1
            snippet = data[[h//5]].copy()
            q = min(row.u, row.c, key=abs) if row.u*row.c > 0 else 0
            lo, hi = np.searchsorted(prior[:, 0], [h-172800, h])
            count = np.sum(abs(prior[lo:hi, 4]) >= abs(q))
            require((row.n, row.ge, row.q) == (hi-lo, count, q), "absolute rank")
            snippet[0, 2:5] = [row.u, row.c, q]
            model = by_start[row.block]
            x = vector(p, snippet)[0]
            z = np.r_[1, np.clip((x-model["mean"])/model["scale"], -4, 4)]
            score = int(np.rint((expit(z @ model["up"])-expit(z @ model["down"]))*1e8))
            reason = "zero" if not q else "rank" if count >= 150 else "tie" if not score else (
                "same" if score*row.First > 0 else "flip")
            require(hi-lo >= 4096 and (row.z, row.new, row.status) == (score, np.sign(score), reason),
                    ("frozen response", row.d, row.lag_input))
            seen += 1
    require(seen == len(shifts) == 3*len(calls), "all shifts")
    rows = validate_scores(shifts)
    write(dest, dict(original=len(calls), fixed_slot_scenarios=seen, calibrated_values=seen*2,
                     tables=rows, errors=0))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
