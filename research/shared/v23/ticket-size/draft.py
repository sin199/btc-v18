"""Export N versus P for the existing offline V23 gate, without touching its archive."""
import json
from pathlib import Path
import sys

import pandas as pd

from data import M, check, save


def main(folder, dest):
    q = pd.read_csv(folder/"calls.csv")
    fit = pd.read_csv(folder/"fit.csv")
    z = pd.read_csv(folder/"paths.csv", float_precision="round_trip")
    for arm in ("N", "P"):
        f = fit.loc[fit.model == arm, ["block", "original", "start", "last"]].rename(columns={"original": "A"})
        q = q.merge(f, on=["block", "A"], how="left", validate="many_to_one")
        q.rename(columns={"last": "last_"+arm, "start": "start_"+arm}, inplace=True)
    check(len(q) == 497 and (q.start_N == q.start_P).all(), "unequal cutoff")
    locks = pd.DataFrame(dict(t=q.t, train_cut=q.start_N, train_last=q.last_N,
                              baseline_train_last=q.last_P, feature_end=q.t,
                              baseline_feature_end=q.t, decision=q.t, baseline_decision=q.t,
                              side=q.N, baseline_side=q.P))
    labels = {"N": "A", "P": "B"}
    r = z[z.model.isin(labels)]
    check(len(r) == 1988 and r.entry.gt(0).all() and r.exit.gt(0).all(), "coverage")
    obs = pd.DataFrame(dict(t=r.t, arm=r.model.map(labels), delay=r.lag,
                            entry_at=r.t+M*r.lag+r.entry_ms,
                            exit_at=r.t+M*(r.lag+30)+r.exit_ms, entry=r.entry,
                            exit=r.exit, funding=r.funding, hit=r.hit, net14=r.net14,
                            net30=r.net30))
    plan = dict(id="LC07", question="Do trade counts improve original short corrections at both delays?",
                baseline="P, separate side fits without trade count features",
                evidence="historical_replay", start="2025-06", end_exclusive="2026-12",
                expected_n=497, wait_minutes={"A": 0, "B": 0})
    dest.mkdir()
    (dest/"plan.json").write_text(json.dumps(plan, indent=2)+"\n", encoding="utf-8")
    save(locks, dest, "locked")
    save(obs, dest, "observed")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
