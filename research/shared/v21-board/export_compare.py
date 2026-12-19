"""Compare archived Binance BTC signals on identical T+30/60 minute exits."""
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
LEGACY = HERE.parents[1] / "codex-b/versions/results"
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "v21-team"))
sys.path.insert(0, str(HERE.parent / "v21-funding"))
from market import DAY, END, LAST, SLOT, STEP, load, read
from settle5 import _after_cost, _quote

# START in versions/signals.py is a candle open. T is its closing timestamp.
FIRST = LAST + 275 * DAY + STEP  # 2026-09-17 00:05 UTC
FINAL = END - 12 * STEP         # 2026-12-15 23:00 UTC
VERSIONS = {"V15": "V15", "V16": "V16", "V17.1": "V17"}


def legacy_signals():
    alerts = read(LEGACY / "alerts.csv.gz")
    alerts = alerts[(alerts.venue == "bn") & alerts.method.isin(VERSIONS)]
    grid = read(LEGACY / "decisions.csv.gz")
    grid = grid[grid.venue == "bn"]
    np.testing.assert_array_equal(LAST + (grid.i + 1) * STEP, np.arange(FIRST, FINAL + STEP, STEP))
    np.testing.assert_array_equal(alerts.ts_ms, LAST + (alerts.i + 1) * STEP)
    for name in VERSIONS:
        fired = grid[grid[name] != 0]
        observed = alerts[alerts.method == name]
        np.testing.assert_array_equal(observed[["i", "s"]], fired[["i", name]])
    # V16 emits only trend starts, not every five-minute bar of an active trade.
    starts = read(LEGACY / "trend.csv")
    starts = starts[starts.t.between(FIRST, FINAL)]
    np.testing.assert_array_equal(alerts[alerts.method == "V16"][["ts_ms", "s", "entry"]],
                                  starts[["t", "s", "entry"]])
    # V17.1 has already waited one bar for the V15 signal to pass review.
    seeds = {(r.ts_ms + STEP, r.s) for r in alerts[alerts.method == "V15"].itertuples()}
    if any((r.ts_ms, r.s) not in seeds for r in alerts[alerts.method == "V17.1"].itertuples()):
        raise ValueError("Unpaired V17.1 review")
    return alerts


def original_clock():
    data = read(HERE.parent / "v21-clock/results/ledger.csv.gz")
    chosen = data[(data.period == "main") & (data.window == "open") & (data.venue == "bn")
                  & data.s000 & data.t.between(FIRST, FINAL)]
    # R10 pairs clocks up to T+12h. Check the complete original clock, including
    # the final unpaired 16:00 slot, against R9's unshifted selection history.
    grid = read(HERE.parent / "v21-repeat/results/grid.csv.gz")
    grid = grid[(grid.period == "main") & (grid.window == "open")
                & (grid["shift"] == 0) & grid.t.between(FIRST, FINAL)]
    times = np.arange(FIRST - STEP, END, SLOT)
    np.testing.assert_array_equal(grid.t, times[times % DAY != 0])
    repeated = grid[grid.chosen & (grid.prior > 0)]
    np.testing.assert_array_equal(chosen[["t", "side"]], repeated[["t", "side"]])
    return chosen


def simulate(bars, slots, version, t, side):
    if not FIRST <= t <= FINAL or t % STEP or side not in (-1, 1):
        raise ValueError(f"Invalid signal {version} {t} {side}")
    opened = t + STEP
    entry = _quote(bars, opened, "o")
    if not np.isfinite(entry):
        raise ValueError(f"Unpriced entry at {opened}")
    row = dict(version=version, t=t, side=side, entry=entry)
    # The first settlement strictly after entry can fall on the exit boundary.
    due = (opened // SLOT + 1) * SLOT
    for minutes in (30, 60):
        end = t + minutes * 60_000
        finish = _quote(bars, end - STEP, "c")
        if not np.isfinite(finish):
            raise ValueError(f"Unpriced exit at {end}")
        funding = 0.
        if due <= end:
            rate, mark, source = slots[due]
            if source == "missing" or not np.isfinite([rate, mark]).all() or mark <= 0:
                raise ValueError(f"Missing settlement at {due}")
            funding = -side * 10000 * rate * mark / entry
        gross = side * 10000 * (finish / entry - 1)
        net = _after_cost(entry, finish, side, 5, 2) + funding
        row[f"m{minutes}"] = dict(exit=finish, gross=gross, funding=funding, net=net)
    return row


def compare():
    bars, slots = load("bn")
    records = []
    for r in legacy_signals().itertuples(index=False):
        item = simulate(bars, slots, VERSIONS[r.method], r.ts_ms, r.s)
        a, b = item["m30"], item["m60"]
        np.testing.assert_allclose(
            [item["entry"], a["exit"], a["gross"], a["funding"], a["net"],
             b["exit"], b["gross"], b["funding"], b["net"]],
            [r.entry, r.finish30, r.gross30, r.funded30 - r.net30, r.funded30,
             r.finish, r.gross, r.funding, r.funded], atol=1e-8, rtol=0)
        records.append(item)
    for r in original_clock().itertuples(index=False):
        item = simulate(bars, slots, "V21", r.t, r.side)
        if item["entry"] != r.early_entry:
            raise ValueError(f"R10 entry mismatch at {r.t}")
        records.append(item)
    return sorted(records, key=lambda x: (x["t"], x["version"]))


if __name__ == "__main__":
    rows = compare()
    output = HERE / "public" / "compare.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(rows, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
    for version in (*VERSIONS.values(), "V21"):
        group = [r for r in rows if r["version"] == version]
        print(version, len(group), "signals, mean net bp (30m, 60m):",
              *(round(np.mean([r[k]["net"] for r in group]), 4) for k in ("m30", "m60")))
