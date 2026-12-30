"""Fixed-time quarter-input delay stress. This never allocates a replacement opportunity."""
from hashlib import sha256
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from margin_clock.common import M, START, check, save, perp
from margin_clock.model import score
from .flow import HERE, GAP, agree, pressure, read_grid, verify
from .predict import features, MIN_WARM, LIMIT
from .source import schedule, bounds, ROLLS, parse, read_pins

SHIFTS = (0, 1, 5)


def values(cache, points):
    pins = read_pins(HERE/"inputs/quarters.csv")
    base = points[["d", "h", "block", "window", "month", "p", "First"]]
    entries = []
    for roll in ROLLS:
        if roll.year < 2023 or (roll.year == 2023 and roll.month < 12):
            continue
        finish = int((roll+pd.DateOffset(months=3)).value//10**6)
        group = base[base.h.between(roll.value//10**6, finish-1)].copy()
        combo = pd.concat([group.assign(lag_input=shift) for shift in SHIFTS])
        for tag, title in (("um", "u"), ("cm", "c")):
            jobs = [x for x in schedule() if x.roll == roll and x.market == tag]
            data = []
            for j in jobs:
                net, info = parse(j, cache/j.name)
                check(sha256(net.tobytes()).hexdigest() == pins[j.url]["flow_sha256"], "quantity version")
                data.append(net)
            offsets = (combo.h.to_numpy()-bounds(jobs[0])[0])//M-combo.lag_input.to_numpy()
            combo[title] = pressure(np.concatenate(data), offsets)
        entries.append(combo)
    whole = pd.concat(entries, ignore_index=True)
    whole["q"] = agree(whole.u.to_numpy(), whole.c.to_numpy())
    return whole


def check_threshold(frame, grid):
    eligible = grid[grid.ok.eq(1)]
    stamp = START+(eligible.h.to_numpy()+1)*M
    values = abs(eligible.q.to_numpy())
    clock = frame.d.to_numpy()
    lo, hi = np.searchsorted(stamp, [clock-120*1440*M, clock])
    total = np.array([int((values[i:j] >= abs(k)).sum()) for i, j, k in zip(lo, hi, frame.q, strict=True)])
    return hi-lo, total


def run(cache, bars, grid_dir, dest):
    verify("ORIGIN", "GRID", "ENGINE", "LOCK", "LAG_MODEL")
    roster = pd.read_csv(HERE/"lock/calls.csv").query("clock == 'Q'").sort_values("d")
    p, grid = perp(bars), read_grid(grid_dir)
    frame = values(cache, roster)
    frame["n"], frame["ge"] = check_threshold(frame, grid)
    frame["z"] = 0
    frame["new"] = 0
    for block in json.loads((HERE/"lock/models.json").read_text())["blocks"]:
        mask = (frame.block == block["start"]) & frame.q.ne(GAP)
        part = frame.loc[mask].copy()
        part["h"] = (part.h-START)//M
        pred = score(features(p, part), block["fits"]["First"])
        frame.loc[mask, "z"] = pred
        frame.loc[mask, "new"] = np.sign(pred)
    frame["status"] = np.select(
        [frame.q.eq(GAP), frame.n.lt(MIN_WARM), frame.q.eq(0), frame["ge"].ge(LIMIT),
         frame.new.eq(0), frame["new"].ne(frame.First)],
        ["missing", "warm", "zero", "rank", "tie", "flip"], default="same")
    frame = frame.sort_values(["lag_input", "d"]).reset_index(drop=True)
    base = frame[frame.lag_input == 0]
    for k in ("d", "u", "c", "q", "n", "ge", "First"):
        check(np.array_equal(base[k], roster[k]), ("zero-latency reproduction", k))
    check((base.status == "same").all() and np.array_equal(base.z, roster.z_First), "exact replay")
    dest.mkdir()
    save(frame, dest/"inputs.csv.gz")
    table = frame.groupby(["window", "lag_input", "status"]).size().reset_index(name="n")
    save(table, dest/"counts.csv")
    print(table.to_string(index=False))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
