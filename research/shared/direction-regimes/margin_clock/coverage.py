"""Independent wave denominator. Include opposite, silent and absent recommendations."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .common import HERE, OLD, ROOT, AGES, CALENDARS, WINDOWS, TIMES, M, check, save, verify
from .analysis import columns


def align(d, when, delay):
    # 60-minute cooldown makes at most one alert possible in the 25-minute lookback.
    received = d + M*delay
    check((np.diff(received) >= 60*M).all(), "deduplication")
    k = np.searchsorted(received, when-5*M, side="right")-1
    start = np.r_[received, -10**15][k]
    return np.where((k >= 0) & (start >= when-30*M), k, -1)


def cross(waves, calls, age, window, delay, edge):
    when = waves.touch.to_numpy()+edge*1000
    truth = waves.side.to_numpy()
    facts = dict(age=age, window=window, wait=delay, edge=edge)
    detail = {"touch": waves.touch.to_numpy(), "side": truth}
    report = []
    joint = []
    flags = {}
    masks = {"all": truth != 0, "up": truth == 1, "down": truth == -1}
    for arm in CALENDARS:
        z = calls[calls.arm == arm].sort_values("d")
        d = z.d.to_numpy()
        k = align(d, when, delay)
        detail[arm+"_d"] = np.r_[d, 0][k]
        for method in columns(arm):
            signal = np.r_[z[method].to_numpy(), 0][k]
            status = signal*truth
            flags[(arm, method)] = status
            if method == "X" or (arm == "P" and method == "O"):
                detail[arm+"_"+method] = signal
            for group, use in masks.items():
                total = int(use.sum())
                correct = int((use & (status == 1)).sum())
                opposite = int((use & (status == -1)).sum())
                silent = int((use & (status == 0) & (k >= 0)).sum())
                none = int((use & (k < 0)).sum())
                check(correct+opposite+silent+none == total, "complete events")
                report.append(dict(**facts, arm=arm, method=method, group=group,
                                   total=total, aligned=correct, opposite=opposite,
                                   silent=silent, absent=none, missed=total-correct,
                                   recall=correct/total))
    x = flags[("J", "X")]
    for label in ("O", "X"):
        old = flags[("P", label)]
        for group, use in masks.items():
            for p in [1, -1, 0]:
                for j in [1, -1, 0]:
                    cells = (old == p) & (x == j) & use
                    joint.append(dict(**facts, old=label, group=group, P=p, J=j,
                                      count=int(cells.sum())))
    links = pd.DataFrame(detail)
    links = links[(links.P_d != 0) | (links.J_d != 0)].assign(**facts)
    return report, joint, links


def calculate(events, decisions):
    report, pairs, evidence, overlap = [], [], [], []
    for window in WINDOWS:
        waves = events[events.window == window].sort_values("touch")
        for age in AGES:
            z = decisions[(decisions.age == age) & (decisions.window == window)]
            sets = [set(z[z.arm == arm].d) for arm in CALENDARS]
            overlap.append(dict(age=age, window=window, P=len(sets[0]), J=len(sets[1]),
                                shared=len(sets[0] & sets[1]), union=len(sets[0] | sets[1])))
            for delay in TIMES:
                for edge in (0, 59):
                    rows, table, frame = cross(waves, z, age, window, delay, edge)
                    report.extend(rows)
                    pairs.extend(table)
                    evidence.append(frame)
    return (pd.DataFrame(report), pd.DataFrame(pairs), pd.concat(evidence, ignore_index=True),
            pd.DataFrame(overlap))


def run(out):
    verify("INPUTS", "DESIGN", "FORECAST", "CONFIRM")
    decisions = pd.read_csv(HERE/"locked/calls.csv")
    events = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    stats, joint, links, overlap = calculate(events, decisions)
    ref = pd.read_csv(OLD/"chronology-results/coverage.csv")
    ref = ref[ref.method == "P60"].assign(wait=lambda f: f.lag//60-1)
    match = stats.query("arm == 'P' and age == 5 and method == 'O'").merge(
        ref, on=["group", "edge", "wait", "window"], validate="1:1")
    check(len(match) == 24, "reference groups")
    for key in ["total", "aligned", "opposite", "missed"]:
        check(np.array_equal(match[key+"_x"], match[key+"_y"]), "frozen P coverage")
    out.mkdir()
    for table, name in [(stats, "waves.csv"), (joint, "joint.csv"),
                        (links, "links.csv.gz"), (overlap, "overlap.csv")]:
        save(table, out/name)
    print("wave comparisons", len(stats), len(joint), len(links), len(match))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
