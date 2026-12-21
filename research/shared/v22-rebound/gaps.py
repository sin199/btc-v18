"""Post-result missingness diagnostics. Never fills a price or changes scoring."""
import csv
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import sys

import numpy as np

from feed import DAY, INDEX, START, TIMES, read, write


def counts(**fields):
    return {k: int(np.count_nonzero(x)) for k, x in fields.items()}


def bounds(n, a, m, b, unknown):
    # Unobserved records can belong to either group. Assigning fewer cannot
    # produce a more extreme gap than assigning the rest to the favourable side.
    lo = min(a/(n+i) - (b+unknown-i)/(m+unknown-i) for i in range(unknown+1))
    hi = max((a+i)/(n+i) - b/(m+unknown-i) for i in range(unknown+1))
    return [lo, hi]


def main(archive, results, dest):
    data, _, _ = read(archive)
    with gzip.open(results/"ledger.csv.gz", "rt") as f:
        rows = list(csv.DictReader(f))
    t = TIMES[TIMES >= START]
    assert np.array_equal(t, [int(r["T"]) for r in rows])
    ix = INDEX[TIMES >= START]
    state = np.array([bool(r["range"]) for r in rows])
    first = np.array([bool(r["p1"] and r["c31"]) for r in rows])
    later = np.array([bool(r["p32"] and r["c62"]) for r in rows])
    issued = np.array([bool(r["v15"]) for r in rows])
    a = state & first & later
    summary = {"A_missing": counts(state=~state, first=~first, later=~later, any=~a)}
    bad = np.isnan(data["swap"][:, 4])
    prefix = np.r_[0, bad.cumsum()]
    basis = ~np.isfinite(data["index"][:, 3]+data["mark"][:, 3])
    mark = np.r_[0, basis.cumsum()]
    # Union of dependencies across current and six prior raw decisions.
    hour = ((ix-5)//12)*12
    hours = prefix[hour] != prefix[hour-1800]
    # Also include completed hours between earliest and most recent decision.
    last = ((ix+1)//12)*12
    hours |= prefix[hour] != prefix[last]
    recent = prefix[ix+1] != prefix[last]
    historical = np.zeros(len(ix), bool)
    for d in range(1, 21):
        past = ix-d*288
        historical |= prefix[past+1] != prefix[past-6]
    quotes = mark[ix+1] != mark[ix-78]
    bad_b = hours | recent | historical | quotes
    assert np.array_equal(~issued, bad_b)
    summary["B_missing"] = counts(hours=hours, unfinished_hour=recent, past_volume=historical,
                                  basis=quotes, hours_and_past=hours & historical, any=bad_b)
    daily = []
    for x in np.split(np.arange(len(ix)), 180):
        stamp = datetime.fromtimestamp(int(t[x[0]])/1000, timezone.utc).date()
        daily.append((stamp, a[x].sum(), issued[x].sum(), hours[x].sum(),
                      recent[x].sum(), historical[x].sum(), quotes[x].sum()))
    summary["days_no_v15_clock"] = sum(int(row[2] == 0) for row in daily)
    with (results/"summary.csv").open() as f:
        stat = {r["group"]: r for r in csv.DictReader(f) if r["split"] == "all"}
    n, hits, m, correct = [int(stat[g][v]) for g in ("A_range","A_other") for v in ("n","right")]
    summary["A_outer_gap"] = bounds(n, hits, m, correct, int((~a).sum()))
    chosen = {r["T"] for r in rows if r["B_target"] == "1" and r["control_accuracy"]
              and r["p32"] and r["c62"]}
    with gzip.open(results/"pairs.csv.gz", "rt") as f:
        refs = [int(r["control_T"]) for r in csv.DictReader(f) if r["T"] in chosen]
    summary.update(used_controls=len(refs), distinct_controls=len(set(refs)))
    total = sum(int(r["B_target"]) for r in rows)
    assert len(refs) == 20 * len(chosen) and len(chosen) == int(stat["B_matched"]["n"])
    observed = int(stat["B_matched"]["right"])-float(stat["B_matched"]["control_accuracy"])*len(chosen)
    summary["B_identified_outer_gap"] = [
        (observed+sign*(total-len(chosen)))/total for sign in (-1, 1)]
    dest.mkdir()
    write(dest/"daily.csv", "date priced known_v15 hours partial_hour prior_volume quotes", daily)
    (dest/"diagnosis.json").write_text(json.dumps(summary, sort_keys=True, indent=2)+"\n")


if __name__ == "__main__":
    assert __debug__
    main(*map(Path, sys.argv[1:]))
