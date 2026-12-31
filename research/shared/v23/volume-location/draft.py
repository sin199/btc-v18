"""Export V versus U for the existing offline V23 gate, without touching its archive."""
import json
from pathlib import Path
import sys

import pandas as pd

from data import M, check, save


def main(folder, dest):
    q = pd.read_csv(folder/"calls.csv")
    fit = pd.read_csv(folder/"fit.csv")
    z = pd.read_csv(folder/"paths.csv", float_precision="round_trip")
    for arm in ("V", "U"):
        f = fit.loc[fit.model == arm, ["block", "e", "start", "last"]]
        q = q.merge(f, on=["block", "e"], how="left", validate="many_to_one")
        q.rename(columns={"last": "last_"+arm, "start": "start_"+arm}, inplace=True)
    check(len(q) == 670 and (q.start_V == q.start_U).all(), "unequal cutoff")
    locks = pd.DataFrame(dict(t=q.t, train_cut=q.start_V, train_last=q.last_V,
                              baseline_train_last=q.last_U, feature_end=q.t,
                              baseline_feature_end=q.t, decision=q.t, baseline_decision=q.t,
                              side=q.V, baseline_side=q.U))
    labels = {"V": "A", "U": "B"}
    r = z[z.model.isin(labels)]
    check(len(r) == 2680 and r.entry.gt(0).all() and r.exit.gt(0).all(), "coverage")
    obs = pd.DataFrame(dict(t=r.t, arm=r.model.map(labels), delay=r.lag,
                            entry_at=r.t+M*r.lag+r.entry_ms,
                            exit_at=r.t+M*(r.lag+30)+r.exit_ms, entry=r.entry,
                            exit=r.exit, funding=r.funding, hit=r.hit, net14=r.net14,
                            net30=r.net30))
    plan = dict(id="LC06", question="Do volume-weighted residuals improve both delays?",
                baseline="U, unit-weighted profile on the same frozen LC05 issuance times",
                evidence="historical_replay", start="2024-12", end_exclusive="2026-12",
                expected_n=670, wait_minutes={"A": 0, "B": 0})
    dest.mkdir()
    (dest/"plan.json").write_text(json.dumps(plan, indent=2)+"\n", encoding="utf-8")
    save(locks, dest, "locked")
    save(obs, dest, "observed")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
