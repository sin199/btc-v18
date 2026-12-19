"""Rebuild the dashboard's paired BTC replay archive from R10 and R6 inputs."""
import json
import math
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
CLOCK = HERE.parent / "v21-clock"
RESULTS = CLOCK / "results"
sys.dont_write_bytecode = True
sys.path.insert(0, str(CLOCK))
from effects10 import STATES
from price10 import prices
from market6 import STEP, SLOT, read, venue_data

SHOW = ("s000", "s110", "s111")
TIMES = ("early", "wait", "late")
FIELDS = ("entry", "exit", "gross", "net", "funding", "funded", "stress_funded")


def main_window(file):
    frame = read(RESULTS / file)
    return frame[(frame.period == "main") & (frame.window == "open")]


def history(book):
    data = venue_data("main")
    tapes = {v: bars[list("ohlcv")].to_numpy() for v, (bars, _) in data.items()}
    signals = book[book[list(SHOW)].any(axis=1)].sort_values(["t", "side", "venue"])
    if signals.duplicated(["t", "side", "venue"]).any():
        raise ValueError("Duplicate venue signal")
    keys = ["t", "side", "prior0", *SHOW]
    np.testing.assert_array_equal(signals[signals.venue == "bn"][keys],
                                  signals[signals.venue == "by"][keys])
    for r in signals.itertuples(index=False):
        bars, slots = data[r.venue]
        i = (r.t - int(bars.t.iat[0])) // STEP
        if i < 24 or i + 144 > len(bars) or bars.t.iat[i] != r.t:
            raise ValueError(f"Incomplete replay at {r.t}")
        tape = tapes[r.venue][i-24:i+144]
        # Check every execution, including clocks outside this signal's selection.
        replay = prices(tape[24:], r.side, slots.get(r.t + SLOT), getattr(r, r.venue + "_atr"))
        row = dict(venue=r.venue, t=r.t, side=r.side, prior=r.prior0,
                   **{s: bool(getattr(r, s)) for s in SHOW})
        for clock in TIMES:
            expected = replay[clock]
            for key in ("entry_i", "exit_i", "status"):
                if getattr(r, clock + "_" + key) != expected[key]:
                    raise ValueError(f"Inconsistent {clock} {key} at {r.t}")
            quote = {k: getattr(r, clock + "_" + k) for k in FIELDS}
            np.testing.assert_allclose(list(quote.values()), [expected[k] for k in FIELDS],
                                       rtol=0, atol=1e-8, equal_nan=True)
            # A missing settlement must not erase known prices or pre-funding P&L.
            row[clock] = {k: None if math.isnan(x) else x for k, x in quote.items()}
        row["bars"] = [[r.t + j * STEP, *bar] for j, bar in enumerate(tape.tolist(), -24)]
        yield row


def check_portfolios(book, rows):
    """Reproduce R10's shared complete-case mask before comparing summaries."""
    missing = ((book.s000 & (book.early_funded.isna() | book.wait_funded.isna())) |
               (book[list(STATES)].any(axis=1) & book.late_funded.isna()))
    excluded = set(book.loc[missing, ["venue", "side", "t"]].itertuples(index=False, name=None))
    summary = main_window("portfolios.csv")
    summary = summary[summary.state.isin(SHOW)]
    keys = ["venue", "side", "state", "clock"]
    if len(summary) != 20 or summary.duplicated(keys).any():
        raise ValueError("Expected 20 unique portfolio summaries")
    for p in summary.itertuples(index=False):
        group = [r for r in rows if r["venue"] == p.venue and r["side"] == p.side and r[p.state]]
        missing_count = sum(r[p.clock]["funded"] is None for r in group)
        valid = [r[p.clock] for r in group if (p.venue, p.side, r["t"]) not in excluded]
        np.testing.assert_array_equal([len(group), missing_count, len(valid)], [p.selected, p.missing, p.n])
        total = sum(x["funded"] for x in valid)
        actual = [total, total / p.complete if p.complete else np.nan]
        actual.extend(np.mean([x[k] for x in valid]) if valid else np.nan
                      for k in ("funded", "gross", "funding"))
        actual.append(np.mean([x["funded"] > 0 for x in valid]) if valid else np.nan)
        np.testing.assert_allclose(actual, [p.total, p.per_slot, p.mean, p.gross, p.funding, p.win],
                                   rtol=0, atol=1e-7, equal_nan=True)
    return len(summary)


if __name__ == "__main__":
    ledger = main_window("ledger.csv.gz")
    records = list(history(ledger))
    count = check_portfolios(ledger, records)
    output = HERE / "public" / "history.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(records, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Verified {len(records)} venue records and {count} portfolio summaries ({output.stat().st_size} bytes)")
