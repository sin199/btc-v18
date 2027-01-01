"""Export J versus O for the existing offline V23 gate, without touching its archive."""
import json
from pathlib import Path
import sys

import pandas as pd

from data import M, check, save


def main(folder, dest):
    q = pd.read_csv(folder/"calls.csv")
    fit = pd.read_csv(folder/"fit.csv")
    z = pd.read_csv(folder/"paths.csv", float_precision="round_trip")
    q = q.loc[q.J == 1].merge(fit, on=["block","e"], how="left", validate="many_to_one")
    check(len(q) == 711 and q.test_start.notna().all(), "cutoff")
    locks = pd.DataFrame(dict(t=q.t, train_cut=q.test_start, train_last=q["last"],
                              baseline_train_last=q["last"], feature_end=q.t,
                              baseline_feature_end=q.t, decision=q.t, baseline_decision=q.t,
                              side=q.j, baseline_side=q.a))
    labels = {"J": "A", "O": "B"}
    r = z[z.model.isin(labels)]
    check(len(r) == 2844 and r.entry.gt(0).all() and r.exit.gt(0).all(), "coverage")
    obs = pd.DataFrame(dict(t=r.t, arm=r.model.map(labels), delay=r.lag,
                            entry_at=r.t+M*r.lag+r.entry_ms,
                            exit_at=r.t+M*(r.lag+30)+r.exit_ms, entry=r.entry,
                            exit=r.exit, funding=r.funding, hit=r.hit, net14=r.net14,
                            net30=r.net30))
    plan = dict(id="LC09", question="Does the buffered joint target improve direction on J clocks?",
                baseline="O, mean usable target on the same J times",
                evidence="historical_replay", start="2024-12", end_exclusive="2026-12",
                expected_n=711, wait_minutes={"A": 0, "B": 0})
    dest.mkdir()
    (dest/"plan.json").write_text(json.dumps(plan, indent=2)+"\n", encoding="utf-8")
    save(locks, dest, "locked")
    save(obs, dest, "observed")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
