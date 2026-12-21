"""Reconstruct V23 minute paths and totals with CSV, Decimal and raw archives."""
import argparse
from collections import defaultdict
import csv
from decimal import Decimal
from pathlib import Path
import subprocess

import numpy as np

HERE = Path(__file__).resolve().parent
FOUNDATION = HERE.parent / "foundation" / "results"
STEP = 300_000
ONE_MINUTE = 60_000
MARGIN = Decimal("0.00000001")
DELAYS = (15, 89, 90)


def read(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def clocks(row):
    t, step = int(row["t"]), int(row["first25_bar"])
    return (t + STEP * (step - 1)) if step else None


def truth(value):
    return value == "True"


def prepare(prices, source_rows):
    market = {}
    for venue, name, width in [("bn", "binance.bin", 10), ("okx", "okx.bin", 9)]:
        market[venue] = np.fromfile(HERE.parents[2] / name, "<f8").reshape(-1, width)
    groups = defaultdict(list)
    for r in read(prices / "bars.csv"):
        groups[r["venue"], int(r["parent"])].append(r)
    keys = { (r["venue"], clocks(r)) for r in source_rows
             if int(r["first25_bar"]) == 3 or (int(r["first25_bar"]) > 3 and int(r["first25_side"]) == 2) }
    evidence = read(prices / "sources.csv")
    assert keys == {(r["venue"], int(r["parent"])) for r in evidence}
    assert set(groups) == {(r["venue"], int(r["parent"])) for r in evidence if r["status"] == "ok"}
    validated = {}
    for venue, parent in sorted(keys):
        if (venue, parent) not in groups:
            validated[venue, parent] = None, "missing"
            continue
        raw = market[venue]
        index = (parent - int(raw[0, 0])) // STEP
        assert raw[index, 0] == parent
        m = sorted(groups[venue, parent], key=lambda r: int(r["t"]))
        assert [int(r["t"]) - parent for r in m] == [0, 60_000, 120_000, 180_000, 240_000]
        minute_prices = [[Decimal(z[k]) for k in ("open", "high", "low", "close")] for z in m]
        minute_ohlc = [minute_prices[0][0], max(x[1] for x in minute_prices),
                      min(x[2] for x in minute_prices), minute_prices[-1][3]]
        parent_ohlc = [Decimal(str(x)) for x in raw[index, 1:5]]
        validated[venue, parent] = (m, "verified") if minute_ohlc == parent_ohlc else (None, "ohlc_mismatch")
    return market, validated


def direction(row, candles, raw):
    parent = clocks(row)
    if candles is None:
        return parent, int(row["first25_side"]), STEP
    t, i = int(row["t"]), int(row["i"])
    assert int(raw[i, 0]) + STEP == t
    close = Decimal(str(raw[i, 4]))
    for candle in candles:
        up = Decimal(candle["high"]) - close >= close / 400 - MARGIN
        down = close - Decimal(candle["low"]) >= close / 400 - MARGIN
        if up or down:
            return int(candle["t"]), 2 if up and down else 1 if up else -1, ONE_MINUTE
    raise AssertionError("missing touch in verified parent")


def interval_label(side, touch_at, touch_side, size, start_ms, latency):
    if latency >= 90:
        return "expired"
    if side == 0:
        return "flat"
    if touch_at is None:
        return "untouched"
    lower = (touch_at - start_ms) / 1000 - latency
    upper = lower + size / 1000
    if upper <= 600:
        return "too_early"
    if touch_side == -side:
        return "opposite"
    if lower < 600:
        return "time_uncertain"
    return "both_sides" if touch_side == 2 else "same_side"


def verify(prices, out):
    subprocess.run(["sha256sum", "--quiet", "-c", "INPUTS.sha256"], cwd=HERE, check=True)
    if prices.resolve() == HERE / "prices":
        subprocess.run(["sha256sum", "--quiet", "-c", "PRICES.sha256"], cwd=HERE, check=True)
    source = read(FOUNDATION / "ledger.csv")
    checks = read(out / "ledger.csv")
    assert len(source) == len(checks) == 3456
    market, validation = prepare(prices, source)
    statuses = {(r["venue"], int(r["parent"])): r["status"] for r in read(out / "validated.csv")}
    assert {k:v[1] for k,v in validation.items()} == statuses
    assert len(statuses) == 101
    outcomes = defaultdict(list)
    for before, after in zip(source, checks):
        for k in ("venue", "calendar", "rule", "i", "t", "side", "early", "joint"):
            assert before[k] == after[k], (k, before[k], after[k])
        candles, evidence = validation.get((before["venue"], clocks(before)), (None, "coarse_sufficient"))
        assert evidence == after["evidence"]
        stamp, direction_side, size = direction(before, candles, market[before["venue"]])
        actual_stamp = int(float(after["touch_open"])) if after["touch_open"] else None
        assert (stamp, direction_side, size) == (actual_stamp, int(after["touch_side"]), int(after["width_ms"]))
        s = int(before["side"])
        for delay in DELAYS:
            label = interval_label(s, stamp, direction_side, size, int(before["t"]), delay)
            joint = truth(before["joint"])
            early = truth(before["early"])
            assert label == after[f"state{delay}"]
            assert truth(after[f"early{delay}"]) == (early and label == "same_side")
            assert truth(after[f"joint{delay}"]) == (joint and label == "same_side")
            possible = label in ("same_side", "time_uncertain", "both_sides")
            assert truth(after[f"jointUpper{delay}"]) == (joint and possible)
        key = (before["venue"], before["calendar"], before["rule"])
        outcomes[key].append(after)

    for r in read(out / "summary.csv"):
        group = outcomes[r["venue"], r["calendar"], r["rule"]]
        rows = group if r["side"] == "0" else [z for z in group if z["side"] == r["side"]]
        assert len(rows) == int(r["alerts"])
        for delay in DELAYS:
            for field in ("early", "joint", "jointUpper"):
                key = f"{field}{delay}"
                assert sum(truth(z[key]) for z in rows) == int(r[key])
    print(f"{len(validation)} windows and {len(checks)} decisions independently verified.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("prices", type=Path)
    ap.add_argument("results", type=Path)
    args = ap.parse_args()
    verify(args.prices, args.results)
