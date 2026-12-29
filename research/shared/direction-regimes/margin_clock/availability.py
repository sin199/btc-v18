"""Separate unavailable history, actually unchanged records and training-only label losses."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .common import M, DAY, START, AGES, WINDOWS, CUTS, HERE, check, save, verify, perp, positions


def calculate(bars, m, calendar, training, attrition):
    # Rolling convention is d-relative, independent from the production selector.
    t = np.arange(10200, len(bars), 5)
    clock = START+t*M
    hi = pd.Series(bars[:, 1]).rolling(11).max().to_numpy()
    lo = pd.Series(bars[:, 2]).rolling(11).min().to_numpy()
    vol = pd.Series(bars[:, 4])
    quiet = ((hi[t-1]*500 <= lo[t-1]*501) & (vol.rolling(61).min().to_numpy()[t-1] > 0))
    labeled = vol.rolling(34).min().shift(-35).to_numpy()[t] > 0
    complete = pd.Series((m >= 0).all(axis=1)).rolling(61).sum().to_numpy() == 61
    repeated = np.r_[0, np.all(m[1:] == m[:-1], axis=1)]
    no_update = pd.Series(repeated).rolling(60).sum().to_numpy() == 60
    spans = [("training", k-541*DAY, k-DAY) for k in CUTS[:-1]] + [
        (label, begin, end) for label, (begin, end) in WINDOWS.items()]
    counts = []
    for age in AGES:
        valid = complete[t-age]
        stalled = no_update[t-age] & valid
        for label, start, stop in spans:
            fit = label == "training"
            at = (clock >= start) & (clock+36*M <= stop)
            core = at & quiet
            lost = core & ~valid
            use = core & valid
            n = int((use & labeled).sum()) if fit else int(use.sum())
            if fit:
                subset = training[(training.age == age) & (training.block == stop+DAY)]
                check(len(subset) == 1 and n == subset.n.iloc[0], "training size")
            else:
                part = attrition[(attrition.age == age) &
                                 (attrition.month.isin(pd.to_datetime(clock[at], unit="ms").strftime("%Y-%m")))]
                full = quiet & (clock >= start) & (clock < stop)
                check(int((full & ~valid).sum()) == int(part.margin_gap.sum()), "screen gaps")
            counts.append(dict(age=age, group=label, start=start, stop=stop, minutes5=int(at.sum()),
                               quiet=int(core.sum()), missing=int(lost.sum()),
                               no_change_hour=int((use & stalled).sum()),
                               future_gap=int((use & ~labeled).sum()) if fit else 0, used=n))
    issued = []
    for (age, name, arm), part in calendar.groupby(["age", "window", "arm"]):
        pts = (part.d.to_numpy()-START)//M - age
        ok = complete[pts]
        check(np.array_equal(ok, part.margin), "chosen status")
        issued.append(dict(age=age, window=name, arm=arm, decisions=len(part), missing=int((~ok).sum()),
                           no_change_hour=int((ok & no_update[pts]).sum()),
                           flat_net15=int((ok & part.net15.eq(0)).sum())))
    return pd.DataFrame(counts), pd.DataFrame(issued)


def run(inputs, source, output):
    verify("INPUTS", "MARKET", "CALENDAR", "FORECAST")
    groups, actions = calculate(perp(inputs), positions(source), pd.read_csv(HERE/"calendar/calendar.csv"),
                                pd.read_csv(HERE/"locked/training.csv"), pd.read_csv(HERE/"calendar/attrition.csv"))
    output.mkdir()
    save(groups, output/"counts.csv")
    save(actions, output/"selected.csv")
    print(len(groups), len(actions))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
