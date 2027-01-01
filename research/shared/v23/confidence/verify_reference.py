"""Independently count current-policy historical confidence references."""
from argparse import ArgumentParser
import csv
from collections import defaultdict
from dataclasses import asdict, dataclass
from decimal import Decimal
import gzip
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent / 't9' / 'results'
PERIODS = ("90d", "recent")
VENUES = ("bn", "okx")
HORIZONS = (30, 45, 60)
MINUTE_MS = 60_000
DELAY = "5"


@dataclass
class Counts:
    issued: int = 0
    missing: int = 0
    verified: int = 0
    correct: int = 0
    flat: int = 0
    spaced_issued: int = 0
    spaced_missing: int = 0
    spaced_verified: int = 0
    spaced_correct: int = 0
    spaced_flat: int = 0


def read_calls(path):
    groups = defaultdict(list)
    with gzip.open(path, "rt", encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            if row["period"] not in PERIODS or row["delay"] != DELAY:
                continue
            venue, horizon = row["venue"], int(row["h"])
            assert venue in VENUES and horizon in HORIZONS
            vote = int(row["w"])
            assert vote in (-1, 0, 1)
            actual = Decimal(row["actual"]) if row["actual"] else None
            if actual is not None:
                price_delta = Decimal(row["exit_px"]) - Decimal(row["entry"])
                assert actual == (price_delta > 0) - (price_delta < 0)
            groups[row["period"], venue, horizon].append((int(row["t"]), vote, actual))
    return groups


def recount(calls, horizon):
    calls = sorted(calls)
    assert all(b[0] - a[0] == 5 * MINUTE_MS for a, b in zip(calls, calls[1:]))
    counts = {-1: Counts(), 1: Counts()}
    next_available = 0
    selected = []
    for opened_at, vote, outcome in calls:
        if vote == 0:
            continue
        # A missing outcome still reserves the whole display horizon.
        choose = opened_at >= next_available
        if choose:
            next_available = opened_at + horizon * MINUTE_MS
            selected.append(opened_at)
        group = counts[vote]
        group.issued += 1
        group.spaced_issued += choose
        if outcome is None:
            group.missing += 1
            group.spaced_missing += choose
            continue
        matched = vote == outcome
        group.verified += 1
        group.correct += matched
        group.flat += outcome == 0
        group.spaced_verified += choose
        group.spaced_correct += choose and matched
        group.spaced_flat += choose and outcome == 0
    assert all(b - a >= horizon * MINUTE_MS for a, b in zip(selected, selected[1:]))
    return counts


def run(ledger, reference, output):
    groups = read_calls(ledger)
    with reference.open(encoding="utf-8", newline="") as source:
        benchmark = {(row["period"], row["venue"], int(row["h"])): row
                     for row in csv.DictReader(source) if row["delay"] == DELAY}
    assert set(groups) == {(period, venue, h) for period in PERIODS for venue in VENUES for h in HORIZONS}
    cols = {"verified": "w_n", "correct": "w_hits", "spaced_verified": "w_spaced_n",
            "spaced_correct": "w_spaced_hits"}
    all_rows = []
    for key, calls in sorted(groups.items()):
        period, venue, horizon = key
        official = benchmark[key]
        assert len(calls) == int(official["slots"])
        tally = recount(calls, horizon)
        for field, column in cols.items():
            assert sum(getattr(row, field) for row in tally.values()) == int(official[column]), (key, field, tally)
        for side, counts in tally.items():
            assert counts.verified + counts.missing == counts.issued
            assert counts.spaced_verified + counts.spaced_missing == counts.spaced_issued
            all_rows.append(dict(period=period, venue=venue, h=horizon, side=side, **asdict(counts)))
    with output.open("w", encoding="utf-8", newline="") as sink:
        writer = csv.DictWriter(sink, fieldnames=list(all_rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"Verified {len(groups)} period/venue/horizon rows and {len(all_rows)} direction cohorts.")


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("--ledger", type=Path, default=RESULTS / "ledger.csv.gz")
    p.add_argument("--reference", type=Path, default=RESULTS / "summary.csv")
    p.add_argument("--output", type=Path, default=Path(__file__).with_name("verified_reference.csv"))
    args = p.parse_args()
    run(args.ledger, args.reference, args.output)
