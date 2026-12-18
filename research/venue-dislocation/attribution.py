"""Post-run VD-01 diagnosis on unchanged historical calls."""
import argparse
import csv
import gzip
from pathlib import Path

import numpy as np

from study import PERIODS, load_prices, write_csv


def analyze(ledger, output):
    prices = load_prices()
    detail = []
    with gzip.open(ledger, "rt", encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["status"] != "scored":
                continue
            i, side = int(row["i"]), int(row["bn_side"])
            known = float(row["observed_spread_bp"])
            decision = 10_000 * np.log(prices[0, i, 1] / prices[1, i, 1])
            entry = 10_000 * np.log(prices[0, i + 2, 0] / prices[1, i + 2, 0])
            finish = 10_000 * np.log(prices[0, i + 12, 1] / prices[1, i + 12, 1])
            detail.append(dict(period=row["period"], i=i,
                known_to_decision_bp=side * (decision - known),
                decision_to_entry_bp=side * (entry - decision),
                entry_to_finish_bp=side * (finish - entry),
                pair_gross_bp=(float(row["bn_5m_0_0bp"]) + float(row["okx_5m_0_0bp"])) / 2,
                fee_multiplier=(2 + prices[0, i + 12, 1] / prices[0, i + 2, 0]
                                + prices[1, i + 12, 1] / prices[1, i + 2, 0]) / 2))
    summary = []
    for period, _, _ in PERIODS:
        selected = [r for r in detail if r["period"] == period]
        fields = ("known_to_decision_bp", "decision_to_entry_bp", "entry_to_finish_bp", "pair_gross_bp")
        values = {key: np.mean([r[key] for r in selected]) for key in fields}
        summary.append(dict(period=period, n=len(selected), **values,
            break_even_one_way_fee_bp=values["pair_gross_bp"] / np.mean([r["fee_multiplier"] for r in selected])))
    write_csv(output / "attribution.csv", summary)
    write_csv(output / "attribution-detail.csv.gz", detail)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    analyze(args.output / "ledger.csv.gz", args.output)
