"""Independent rolling ranks, historical fills and paired interval verification."""
import argparse
import csv
import gzip
from collections import defaultdict
from pathlib import Path

import numpy as np

from study import COSTS, DELAYS, F, PER_DAY, PERIODS, START, VENUES, WINDOW, load_prices, signals


def close(actual, expected):
    np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=5e-10)


def reference_signals(prices):
    # Sort fixed raw windows directly, independent of pandas rolling quantiles.
    spread = 10_000 * np.log(prices[0, :, 1] / prices[1, :, 1])
    windows = np.lib.stride_tricks.sliding_window_view(spread, WINDOW)
    percentiles = np.array([.01, .99]) * (WINDOW - 1)
    indexes = percentiles.astype(int)
    last = -7
    output = []
    for start in range(0, len(windows) - 2, 256):
        batch = np.sort(windows[start:min(start + 256, len(windows) - 2)], axis=1)
        bounds = batch[:, indexes] + (batch[:, indexes + 1] - batch[:, indexes]) * (percentiles - indexes)
        for i, (lower, upper) in enumerate(bounds, start + WINDOW + 1):
            prev = spread[i - 1]
            side = int(prev < lower) - int(prev > upper)
            if side and i - last > 6:
                output.append((i, side, prev, lower, upper))
                last = i
    return output


def fixtures():
    prices = np.ones((2, WINDOW + 35, 3))
    prices[0, WINDOW + 4:WINDOW + 16, 1] = 1.02
    prices[0, WINDOW + 16:, 1] = .98
    calls, raw, ready, *_ = signals(prices)
    assert not ready[WINDOW] and ready[WINDOW + 1]
    assert calls[WINDOW + 4] == 0 and calls[WINDOW + 5] == -1
    assert raw[WINDOW + 11] == -1 and calls[WINDOW + 11] == 0 and calls[WINDOW + 12] == -1
    cutoff = WINDOW + 17
    for actual, expected in zip(signals(prices[:, :cutoff]), signals(prices), strict=True):
        np.testing.assert_equal(actual, expected[:cutoff])
    prices[1, WINDOW + 4, 2] = 0
    calls, _, ready, *_ = signals(prices)
    assert ready[WINDOW + 4] and not ready[WINDOW + 5:].any() and not calls.any()


def rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def fill(entry, exit_price, direction, fee, slip):
    ratio = exit_price / entry
    return (direction * (ratio - 1) * 10_000 - (ratio + 1) * (slip + fee)
            + direction * fee * slip / 10_000 * (ratio - 1))


def verify(folder):
    fixtures()
    prices = load_prices()
    reference = [x for x in reference_signals(prices) if x[0] >= PERIODS[0][1] * PER_DAY]
    ledger = rows(folder / "ledger.csv.gz")
    daily = defaultdict(lambda: np.zeros(5))
    assert len(ledger) == len(reference)
    checked = 0
    for recorded, (i, side, spread, lower, upper) in zip(ledger, reference, strict=True):
        period, _, stop = next(p for p in PERIODS if p[1] <= i // PER_DAY < p[2])
        assert (int(recorded["i"]), int(recorded["bn_side"]), recorded["period"]) == (i, side, period)
        assert int(recorded["bar_open_ms"]) == START + i * F
        close([float(recorded[k]) for k in ("observed_spread_bp", "low_bp", "high_bp")], [spread, lower, upper])
        if i + 12 >= stop * PER_DAY:
            assert recorded["status"] == "boundary"
            continue
        assert recorded["status"] == "scored"
        key = (period, i // PER_DAY)
        daily[key][0] += 1
        for k, venue in enumerate(VENUES):
            market = prices[k]
            direction = (1 - 2 * k) * side
            exit_price = market[i + 12, 1]
            control = int(np.sign(market[i - 13, 1] - market[i - 1, 1]))
            assert int(recorded[f"{venue}_reversal_side"]) == control
            close(float(recorded[f"{venue}_finish"]), exit_price)
            close(float(recorded[f"{venue}_signal_close"]), market[i, 1])
            for delay in DELAYS:
                entry = market[i + 1 + delay // 5, 0]
                close(float(recorded[f"{venue}_entry_{delay}m"]), entry)
                for fee, slip in COSTS:
                    got = float(recorded[f"{venue}_{delay}m_{fee}_{slip}bp"])
                    close(got, fill(entry, exit_price, direction, fee, slip))
                    checked += 1
            entry = market[i + 2, 0]
            control_bp = fill(entry, exit_price, control, 5, 2) if control else 0.0
            close(float(recorded[f"{venue}_reversal_bp"]), control_bp)
            daily[key][1 + k] += fill(entry, exit_price, direction, 5, 2)
            daily[key][3 + k] += control_bp

    interval_rows = {(r["period"], r["metric"]): r for r in rows(folder / "intervals.csv")}
    for period, first, stop in PERIODS:
        n = stop - first
        values = np.array([daily[period, day] for day in range(first, stop)])
        rng = np.random.default_rng(381407)
        indices = rng.integers(n, size=(10_000, (n + 6) // 7))
        counts = np.array([np.bincount([(start + j) % n for start in sample for j in range(7)][:n],
                                       minlength=n) for sample in indices])
        totals = counts @ values
        metrics = {
            "pair": (totals[:, 1] + totals[:, 2]) / 2,
            "bn": totals[:, 1],
            "okx": totals[:, 2],
            "bn_vs_reversal": totals[:, 1] - totals[:, 3],
            "okx_vs_reversal": totals[:, 2] - totals[:, 4],
        }
        valid = totals[:, 0] > 0
        for name, numerator in metrics.items():
            record = interval_rows[period, name]
            assert int(record["valid"]) == valid.sum()
            assert int(record["n"]) == values[:, 0].sum()
            close([float(record["lo_bp"]), float(record["hi_bp"])],
                  np.percentile(numerator[valid] / totals[valid, 0], [1.25, 98.75]))
    print(f"PASS: boundary fixtures, {len(reference)} signals, {checked} cost scenarios and 10 intervals")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    verify(parser.parse_args().output)
