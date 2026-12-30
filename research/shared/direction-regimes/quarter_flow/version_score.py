"""Score the pre-locked raw-quantity re-estimation under identical end and onset definitions."""
from collections import defaultdict
from pathlib import Path
import sys

import pandas as pd

from margin_clock.common import save, perp, check
from .flow import HERE, verify
from .receipts import cash, market, one, waves
from .grade import score, summarize


def run(bars, dest):
    verify("VARIANT", "VERSIONS", "GRADE", "PATHS", "REVALUE")
    raw = pd.read_csv(HERE/"versions/calls.csv")
    p, tape, rates = perp(bars), market(), cash()
    ref = {w: {k: frame[k].to_numpy() for k in ("touch", "side", "anchor")} for w, frame in waves().items()}
    quotes = pd.DataFrame([one(x, m, p, tape, rates, ref[x.window], defaultdict(set))
                           for x in raw.itertuples(index=False) for m in (2, 5)])
    q = quotes.merge(raw[["clock", "d", "First", "Base", "Close", "block"]], on=["clock", "d"],
                     how="left", validate="many_to_one")
    old = pd.read_csv(HERE/"results/joined.csv.gz").query("clock != 'Old' and minutes in (2,5)")
    results = []
    for name, table in [("raw", q), ("candles", old)]:
        for rule in ("First", "Base", "Close"):
            points = score(table, rule)
            results.append(points.assign(version=name))
    a = pd.concat(results, ignore_index=True)
    table = summarize(pd.concat([a, a.assign(side="all")]),
                      ["window", "clock", "minutes", "rule", "version", "side"])
    table["missed"] = table.window.map(dict(primary=13418, recent=2479))-table.wave
    table.loc[table.side != "all", "missed"] = float("nan")
    check(len(raw)*2 == len(q) and table.n.min() > 0, "coverage")
    dest.mkdir()
    save(q, dest/"prices.csv.gz")
    save(table, dest/"comparison.csv")
    print(table.query("side == 'all' and clock == 'Q' and rule == 'First'")[
        ["window", "minutes", "version", "n", "end_ok", "first_ok", "resolved", "wave", "net7"]].to_string(index=False))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
