"""VD-01 historical-only scoring on the pinned dual-venue archive."""
import argparse
import csv
import gzip
import hashlib
import io
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "research/lab"))
from core import ARCHIVE_END, DAY, F
from evaluate import net, venue_eval

START = ARCHIVE_END - 365 * DAY
PER_DAY = DAY // F
WINDOW = 7 * PER_DAY
VENUES = ("bn", "okx")
PERIODS = (("early", 7, 185), ("late", 185, 365))
DELAYS = (0, 5, 10)
COSTS = ((0, 0), (5, 2), (10, 5))


def load_prices():
    arrays = []
    for line, columns in zip((HERE / "INPUTS.sha256").read_text().splitlines(), (10, 9), strict=True):
        expected, name = line.split()
        raw = (ROOT / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"archive hash mismatch: {name}")
        data = np.frombuffer(raw, dtype="<f8").reshape(-1, columns)
        if not np.array_equal(data[:, 0], START + F * np.arange(365 * PER_DAY)):
            raise ValueError(f"archive time grid mismatch: {name}")
        arrays.append(data[:, [1, 4, 5]])  # open, close, BTC volume
    return np.stack(arrays)


def signals(prices):
    close, volume = prices[:, :, 1], prices[:, :, 2]
    valid = np.all(np.isfinite(close) & (close > 0) & np.isfinite(volume) & (volume > 0), axis=0)
    spread = pd.Series(np.where(valid, 10_000 * np.log(close[0] / close[1]), np.nan))
    reference = spread.shift(2).rolling(WINDOW)
    low = reference.quantile(.01).to_numpy()
    high = reference.quantile(.99).to_numpy()
    known = spread.shift(1).to_numpy()
    ready = np.isfinite(known) & np.isfinite(low) & np.isfinite(high)
    raw = np.select([known < low, known > high], [1, -1], default=0)
    calls = np.zeros(len(raw), dtype=int)
    last = -7
    for i in np.flatnonzero(raw):
        if i - last > 6:
            calls[i] = raw[i]
            last = i
    return calls, raw, ready, known, low, high


def ledger(prices, predictions):
    calls, _, _, known, low, high = predictions
    rows = []
    for period, first, stop in PERIODS:
        lo, hi = first * PER_DAY, stop * PER_DAY
        for i in np.flatnonzero(calls[lo:hi]) + lo:
            side = int(calls[i])
            row = dict(period=period, i=i, bar_open_ms=START + int(i) * F, bn_side=side,
                       observed_spread_bp=known[i], low_bp=low[i], high_bp=high[i],
                       status="boundary" if i + 12 >= hi else "scored")
            if row["status"] == "scored":
                for k, venue in enumerate(VENUES):
                    direction = side * (1 if k == 0 else -1)
                    market = prices[k]
                    finish = market[i + 12, 1]
                    lag_direction = int(np.sign(market[i - 13, 1] - market[i - 1, 1]))
                    row[f"{venue}_reversal_side"] = lag_direction
                    row[f"{venue}_signal_close"] = market[i, 1]
                    row[f"{venue}_finish"] = finish
                    if not np.all(np.isfinite(market[i:i + 13]) & (market[i:i + 13] > 0)):
                        raise ValueError(f"invalid pinned settlement window: {venue} at {i}")
                    for delay in DELAYS:
                        entry = market[i + 1 + delay // 5, 0]
                        row[f"{venue}_entry_{delay}m"] = entry
                        for fee, slip in COSTS:
                            row[f"{venue}_{delay}m_{fee}_{slip}bp"] = net(entry, finish, direction, fee, slip)
                    row[f"{venue}_reversal_bp"] = (
                        net(market[i + 2, 0], finish, lag_direction) if lag_direction else 0.0
                    )
            rows.append(row)
    return rows


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("xb") as raw:
        if path.suffix == ".gz":
            stream = gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0)
        else:
            stream = raw
        with io.TextIOWrapper(stream, encoding="utf-8", newline="") as out:
            writer = csv.DictWriter(out, fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


def daily_results(ledger_rows):
    result = []
    scored = [r for r in ledger_rows if r["status"] == "scored"]
    by_day = {}
    for row in scored:
        by_day.setdefault(row["i"] // PER_DAY, []).append(row)
    for period, first, stop in PERIODS:
        for day in range(first, stop):
            rows = by_day.get(day, [])
            values = dict(period=period, day_start_ms=START + day * DAY, n=len(rows))
            for delay in DELAYS:
                for fee, slip in COSTS:
                    key = f"{delay}m_{fee}_{slip}bp"
                    for venue in VENUES:
                        values[f"{venue}_{key}"] = sum(r[f"{venue}_{key}"] for r in rows)
                    values[f"pair_{key}"] = (values[f"bn_{key}"] + values[f"okx_{key}"]) / 2
            for venue in VENUES:
                values[f"{venue}_reversal_bp"] = sum(r[f"{venue}_reversal_bp"] for r in rows)
            result.append(values)
    return result


def comparisons(days):
    results = []
    for period, _, _ in PERIODS:
        rows = [r for r in days if r["period"] == period]
        n_days = len(rows)
        rng = np.random.default_rng(381407)
        starts = rng.integers(0, n_days, size=(10_000, (n_days + 6) // 7))
        draws = ((starts[:, :, None] + np.arange(7)) % n_days).reshape(10_000, -1)[:, :n_days]
        n = np.array([r["n"] for r in rows])
        denominators = n[draws].sum(axis=1)
        for name in ("pair", *VENUES, "bn_vs_reversal", "okx_vs_reversal"):
            venue = name.split("_")[0]
            daily = np.array([r[f"{venue}_5m_5_2bp"] -
                              (r[f"{venue}_reversal_bp"] if name.endswith("reversal") else 0)
                              for r in rows])
            samples = daily[draws].sum(axis=1)[denominators > 0] / denominators[denominators > 0]
            lo, hi = np.quantile(samples, [.0125, .9875]) if len(samples) >= 9900 else (None, None)
            results.append(dict(period=period, metric=name, n=n.sum(),
                                mean_bp=daily.sum() / n.sum() if n.sum() else None,
                                lo_bp=lo, hi_bp=hi, valid=len(samples)))
    return results


def mean_or_none(values):
    return float(np.mean(values)) if values else None


def summarize(prices, predictions, rows):
    calls, raw, ready, *_ = predictions
    cohort_rows, direction_rows = [], []
    for period, first, stop in PERIODS:
        lo, hi = first * PER_DAY, stop * PER_DAY
        cohort = [r for r in rows if r["period"] == period and r["status"] == "scored"]
        cohort_rows.append(dict(period=period, grid=hi-lo, ready=int(ready[lo:hi].sum()),
                                threshold=int(np.count_nonzero(raw[lo:hi])),
                                cooldown=int(np.count_nonzero(raw[lo:hi]) - np.count_nonzero(calls[lo:hi])),
                                boundary=int(np.count_nonzero(calls[hi-12:hi])), n=len(cohort)))
        for k, venue in enumerate(VENUES):
            direction = 1 if k == 0 else -1
            # Supply the scorer its pre-cohort price history for prior shocks.
            bars = {START + i * F: dict(o=float(prices[k, i, 0]), c=float(prices[k, i, 1]))
                    for i in range(lo - 12, hi)}
            decisions = {START + i * F: dict(side=int(direction * calls[i]),
                         status="ready" if ready[i] else "missing") for i in range(lo, hi)}
            evaluated = venue_eval(bars, decisions, {}, START + lo * F, START + hi * F)
            for side, bucket in ((0, "overall"), (1, "long"), (-1, "short")):
                group = [r for r in cohort if side == 0 or direction * r["bn_side"] == side]
                metrics = evaluated["metrics"] if side == 0 else evaluated["by_side"][bucket]
                assert metrics["alerts"] == len(group)
                gross = f"{venue}_5m_0_0bp"
                main = f"{venue}_5m_5_2bp"
                if group:
                    assert np.isclose(metrics["net_bp"], np.mean([r[main] for r in group]))
                other = VENUES[1 - k]
                direction_rows.append(dict(period=period, venue=venue, side=bucket, n=len(group),
                    events=metrics["events"], hits=metrics["hits"], f1=metrics["f1"],
                    direction_accuracy=mean_or_none([r[gross] > 0 for r in group]),
                    net_positive=mean_or_none([r[main] > 0 for r in group]),
                    gross_bp=mean_or_none([r[gross] for r in group]), net_bp=metrics["net_bp"],
                    reversal_bp=mean_or_none([r[f"{venue}_reversal_bp"] for r in group]),
                    pair_gross_bp=mean_or_none([(r[gross] + r[f"{other}_5m_0_0bp"]) / 2 for r in group]),
                    deviation_from_pair_gross_bp=mean_or_none([(r[gross] - r[f"{other}_5m_0_0bp"]) / 2 for r in group])))
    return cohort_rows, direction_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prices = load_prices()
    predictions = signals(prices)
    rows = ledger(prices, predictions)
    days = daily_results(rows)
    intervals = comparisons(days)
    counts, directions = summarize(prices, predictions, rows)
    stress = []
    for period, _, _ in PERIODS:
        cohort = [r for r in days if r["period"] == period]
        n = sum(r["n"] for r in cohort)
        for delay in DELAYS:
            for fee, slip in COSTS:
                stress.append(dict(period=period, delay_min=delay, fee_bp=fee, slip_bp=slip, n=n,
                    **{f"{venue}_bp": sum(r[f"{venue}_{delay}m_{fee}_{slip}bp"] for r in cohort) / n if n else None
                       for venue in ("pair", *VENUES)}))
    passed = all(r["n"] >= 100 and r["lo_bp"] is not None and r["lo_bp"] > 0
                 if r["metric"] == "pair" else r["mean_bp"] is not None and r["mean_bp"] > 0
                 for r in intervals if not r["metric"].endswith("reversal"))
    args.output.mkdir(parents=True, exist_ok=False)
    for name, table in (("ledger.csv.gz", rows), ("days.csv", days), ("intervals.csv", intervals),
                        ("counts.csv", counts), ("directions.csv", directions), ("stress.csv", stress)):
        write_csv(args.output / name, table)
    status = "PASS" if passed else "FAIL"
    (args.output / "verdict.txt").write_text(f"HISTORICAL_ONLY {status}\n")
    print(f"HISTORICAL_ONLY {status}")


if __name__ == "__main__":
    main()
