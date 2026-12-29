"""Only a forecast update. Four input combinations with a full minute reserved before receipt."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

from .common import HERE, M, START, TIMES, check, perp, positions, save, verify
from .clock import bitcoin, exposure
from .model import base_x, extended, score

ARMS = ("X00", "X10", "X01", "X11", "B1", "F1")
PAIRS = (("X11", "X10"), ("X11", "X00"), ("X01", "X00"), ("X10", "X00"),
         ("X11", "B1"), ("X11", "F1"))


def crossover(p, m, group, fit, lag):
    check(lag in TIMES and group.age.eq(5).all(), "primary lag required")
    ticks = (group.d.to_numpy()-START)//M
    check(np.all(group.block.to_numpy() == fit["block"]) and fit["age"] == 5, "fixed fit")
    current = ticks+lag-1
    base = base_x(p, ticks)
    valid, quiet = bitcoin(p, current)
    later = np.full_like(base, np.nan)
    if valid.any():
        later[valid] = base_x(p, current[valid])
    b_valid = group.margin.to_numpy() == 1
    m_valid, _ = exposure(m, current, 5)
    work = group[["window", "month", "d", "arm", "block", "b"]].copy()
    work["wait"] = lag
    work["update"] = START+current*M
    work["latest"] = START+(current-5)*M
    work["margin_d"] = b_valid.astype(int)
    work["margin_e"] = m_valid.astype(int)
    work["price_e"] = valid.astype(int)
    work["quiet_e"] = (valid & quiet).astype(int)
    for name, x, ref, available in (("X00", base, ticks, b_valid),
                                    ("X10", later, ticks, b_valid & valid),
                                    ("X01", base, current, m_valid),
                                    ("X11", later, current, m_valid & valid)):
        prediction = np.zeros(len(group), dtype=np.int64)
        if available.any():
            ex = extended(x[available], m, ref[available], 5)
            prediction[available] = score(ex, fit["X"])
        work["score_"+name] = prediction
        work[name] = np.sign(prediction)
    simple = np.zeros(len(group), dtype=np.int64)
    if valid.any():
        simple[valid] = score(later[valid], fit["B"])
    work["score_B1"] = simple
    work["B1"] = np.sign(simple)
    work["F1"] = np.where(valid, -np.sign(later[:, 3]), 0).astype(int)
    check(np.array_equal(work.score_X00, group.score_X), "old score changed")
    check(np.array_equal(work.X00, group.X), "old prediction changed")
    check((work.latest < work.d).all() and ((work["update"]+M) == group.d+lag*M).all(),
          "unavailable information")
    return work


def replay(home, p, m):
    orders = pd.read_csv(home/"locked/calls.csv").query("age == 5")
    fits = json.loads((home/"locked/models.json").read_text())["fits"]
    tables = []
    for fit in fits:
        if fit["age"] != 5:
            continue
        group = orders[orders.block == fit["block"]]
        if len(group):
            tables.extend(crossover(p, m, group, fit, wait) for wait in TIMES)
    out = pd.concat(tables, ignore_index=True)
    check(len(out) == len(orders)*2 and not out.duplicated(["d", "arm", "wait"]).any(), "keys")
    return out


def run(inputs, source, path):
    verify("INPUTS", "DESIGN", "MARKET", "CALENDAR", "FORECAST", "UPDATE_CODE")
    result = replay(HERE, perp(inputs), positions(source))
    save(result, path)
    print("updated scenarios", len(result), "no pricing")


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
