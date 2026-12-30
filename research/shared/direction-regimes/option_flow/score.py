"""Apply predeclared pass conditions to a locked set of calls. This module never fits a model."""
from collections import defaultdict
from pathlib import Path
import sys

import numpy as np

from .bound import limit
from .common import HERE, digest, ensure, verify, write_json, write_rows
from .model import PREDICTIONS
from .metrics import SIDES, both, episodes, inference, paired, summary, waves
from .panel import joined


def gate(groups, bands):
    tests = {}
    for window, months in [("primary", 12), ("recent", 6)]:
        stats = {}
        for lag in [2, 5]:
            p = groups[window, "P", lag]
            all_, long, short = [summary(p, "Flow", k) for k in (0, 1, -1)]
            right = all_["first_right"]
            checks = {"twenty_per_month": all_["sent"] >= 20*months,
                      "fifty_each_resolved": min(long["resolved"], short["resolved"]) >= 50}
            for key, x in zip(["all", "long", "short"], [all_, long, short], strict=True):
                checks[key+"_accuracy"] = x["resolved"] > 0 and x["first_right"]*10 >= 7*x["resolved"]
            if window == "primary":
                best = next(i for i in bands if i["minutes"] == lag and i["target"] == "best")
                checks["lower_above_zero"] = best["low"] > 0
            else:
                matches = [j for j in paired(p) if j["measure"] == "first" and j["subset"] == "all"]
                checks["positive_over_best"] = right > max(i["old_ok"] for i in matches)
            stats[lag] = checks
        tests[window] = dict(pass_all=all(all(r.values()) for r in stats.values()), checks=stats)
    tests["candidate"] = tests["primary"]["pass_all"] and tests["recent"]["pass_all"]
    return tests


def tables(panel):
    groups = {}
    out = defaultdict(list)
    catalog = episodes()
    for key, p in panel.groupby(["window", "clock", "minutes"], sort=True):
        window, clock, lag = key
        p = p.sort_values("d").reset_index(drop=True)
        groups[key] = p
        parts = dict(window=window, clock=clock, minutes=lag)
        for name in PREDICTIONS:
            for side, s in SIDES.items():
                labels = dict(**parts, method=name, side=side)
                out["summary"].append(dict(**labels, **summary(p, name, s)))
                out["waves"].append(dict(**labels, **waves(p, catalog[window], name, s)))
        for entry in paired(p):
            out["paired"].append(dict(**parts, **entry))
        for month, sub in p.groupby("month", sort=True):
            for name in ("Flow", "Control", "Base", "Agree"):
                for side, s in SIDES.items():
                    out["monthly"].append(dict(**parts, month=month, method=name, side=side,
                                               **summary(sub, name, s)))
        if window == "primary" and clock == "P" and lag in (2, 5):
            intervals, leave = inference(p)
            out["intervals"].extend([dict(**parts, **r) for r in intervals])
            out["exclusions"].extend([dict(**parts, **r) for r in leave])
    for (window, clock, lag), p in groups.items():
        if lag != 2:
            continue
        q = groups[window, clock, 5]
        for name in PREDICTIONS:
            out["both"].append(dict(window=window, clock=clock, method=name, **both(p, q, name)))
        for base in ("Control", "Base", "free"):
            x = p.Flow.to_numpy() if base != "free" else np.ones(len(p), dtype=int)
            y = p[base].to_numpy() if base != "free" else -x
            out["bounds"].append(dict(window=window, clock=clock, options=base,
                                      **limit(p.side.to_numpy(), q.side.to_numpy(), x, y)))
    return out, gate(groups, out["intervals"])


def run(lock, dest):
    verify("ORIGIN", "CAPTURE", "SOURCE", "MODEL", "BOUND", "DATA", "LOCK", "SCORING")
    ensure(digest(lock/"predictions.csv") == digest(HERE/"lock/predictions.csv"), "prediction file")
    p = joined(lock)
    out, status = tables(p)
    dest.mkdir()
    write_rows(dest/"paths.csv.gz", p.to_dict("records"))
    for key, table in out.items():
        write_rows(dest/(key+".csv"), table)
    write_json(dest/"gates.json", status)
    print("simulation paths", len(p), "candidate", status["candidate"])


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
