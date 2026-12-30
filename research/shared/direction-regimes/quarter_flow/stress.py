"""Use input freshness only as a diagnostic partition, not as a new alert calendar."""
from pathlib import Path
import sys

import pandas as pd

from margin_clock.common import check, save
from .flow import HERE, verify
from .grade import score, summarize


def run(dest):
    verify("LAG_MODEL", "LAG", "RESULT", "EXACT", "STRESS")
    stages = pd.read_csv(HERE/"lag/inputs.csv.gz")
    events = pd.read_csv(HERE/"results/joined.csv.gz").query("clock == 'Q' and minutes in [2,5]")
    exact = pd.read_csv(HERE/"exact/times.csv.gz").query("clock == 'Q'")
    ledger = events.merge(exact[["d", "minutes", "covered", "strict_exact", "first_right", "enrolled"]],
                          on=["d", "minutes"], validate="1:1")
    evals = []
    for wait, r in stages.groupby("lag_input"):
        sub = ledger.merge(r[["d", "status"]], on="d", validate="m:1").reset_index(drop=True)
        check(len(sub) == len(ledger), "lag slots")
        hits = score(sub, "First")
        hits["lag_input"] = wait
        hits["group"] = sub.status.eq("same").map({True: "confirmed", False: "others"})
        hits["covered"] = sub.covered
        hits["extended"] = sub.strict_exact
        hits["resolved_exact"] = sub.enrolled
        hits["hits_exact"] = sub.first_right
        evals.extend([hits, hits.assign(side="all")])
    raw = pd.concat(evals)
    names = ["window", "minutes", "lag_input", "group", "side"]
    stats = summarize(raw, names)
    add = raw.groupby(names)[["covered", "extended", "resolved_exact", "hits_exact"]].sum()
    panel = stats.merge(add.reset_index(), on=names, validate="1:1")
    panel["monthly"] = panel.n/panel.window.map({"primary": 30, "recent": 6})
    panel["exact_rate"] = panel.hits_exact/panel.resolved_exact
    save(panel, dest)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
