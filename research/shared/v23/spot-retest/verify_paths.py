"""Independent LC04 outcome audit from locked calls and four RF01 source files."""
import argparse
from bisect import bisect_right
import hashlib
import json
from math import fsum
from pathlib import Path

import numpy as np
import pandas as pd


M = 60_000
BASE = 1_701_388_800_000  # 2023-12-01 UTC, first archive minute
TEST = 1_733_011_200_000  # 2024-12-01 UTC
END = 1_796_083_200_000   # 2026-12-01 UTC
HASH = {
    "perp.npy": "4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35",
    "index_gap/rank-market/first.npz": "c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520",
    "onset_clock/settlements.csv": "dd04e9310ef431e6487224628ad6ba4d8fa902b47357dae689378abd0935c25b",
    "premium/market/waves.csv.gz": "1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d",
}
BP = ["gross", "funding", "net14", "net30"]
PATH = ["t", "lag", "side", "entry", "exit", "entry_ms", "exit_ms",
        "hit", "strict", "events", *BP]
WAVE = ["model", "lag", "side", "waves", "caught", "late", "wrong", "silent"]


def require(test, reason):
    if not test:
        raise ValueError(reason)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sources(bars, arc):
    def source(name):
        path = (bars if name == "perp.npy" else arc) / name
        require(digest(path) == HASH[name], "source digest mismatch " + name)
        return path

    data = np.load(source("perp.npy"), mmap_mode="r", allow_pickle=False)
    first_minute = (BASE - 1_638_316_800_000) // M  # bars begin 2021-12-01
    candles = data[first_minute:]
    with np.load(source("index_gap/rank-market/first.npz"), allow_pickle=False) as z:
        price, delay, count, suspect = (z[k] for k in ("price", "delay", "count", "suspect"))
    require(len(candles) == len(price) == (END - BASE) // M, "RF01 clock length")
    bad = (candles[:, 4] <= 0) | (suspect != 0)
    price[bad | (count == 0) | (price != candles[:, 0]) | (delay >= 10_000)] = 0
    cash = pd.read_csv(source("onset_clock/settlements.csv"), float_precision="round_trip")
    require(cash.event_ms.is_monotonic_increasing, "settlement clock")
    charges = (cash.event_ms.tolist(), (cash.mark * cash.rate).tolist())
    waves = pd.read_csv(source("premium/market/waves.csv.gz"))
    return (candles, price, delay, bad, charges), waves


def locked(path):
    calls = pd.read_csv(path, usecols=["t", "block", "side", "A", "B", "C"])
    require(len(calls) and calls.side.isin([-1, 1]).all(), "calls sides")
    require(calls[["A", "B", "C"]].isin([0, 1]).all().all(), "calls masks")
    t = calls.t.to_numpy()
    require((t % (5 * M) == 0).all() and (np.diff(t) >= 60 * M).all(), "calls clock")
    require(TEST <= t[0] and t[-1] + 36 * M <= END, "calls range")
    utc = pd.to_datetime(t, unit="ms", utc=True)
    block = ((utc.year - 2023) * 12 + utc.month - 12) // 3
    require(np.array_equal(block, calls.block), "calls block")
    return calls


def strict(candles, delay, bad, start, arrive, entry, side):
    """Called only on correctly signed valid paths. Compare 20 bp by integer ratios."""
    finish = arrive + 30
    ref = int(candles[start - 1, 3])
    if bad[start:finish].any() or abs(entry - ref) * 500 >= ref:
        return 0
    for minute in range(start, finish):
        high, low = map(int, candles[minute, 1:3])
        level = ref if minute < arrive else entry
        up = (high - level) * 500 >= level
        down = (level - low) * 500 >= level
        if up or down:
            if minute < arrive + 5 or (up and down) or up != (side == 1):
                return 0
            return int(minute > arrive + 5 or delay[minute] >= delay[arrive])
    return 0


def reprice(t, lag, side, candles, price, delay, bad, charges):
    start = (t - BASE) // M
    i = start + lag
    j = i + 30
    entry, leave = int(price[i]), int(price[j])
    di, dj = int(delay[i]), int(delay[j])
    row = (t, lag, side, entry, leave, di, dj)
    if not entry or not leave:
        return row + (0, 0, 0) + (np.nan,) * 4
    hit = int(side * (leave - entry) > 0)
    on_time = hit and strict(candles, delay, bad, start, i, entry, side)
    clock, dollars = charges
    # Actual receipt is excluded and actual exit included. Mark is USD, entry cents.
    a = bisect_right(clock, BASE + i * M + di)
    b = bisect_right(clock, BASE + j * M + dj)
    funding = side * fsum(dollars[a:b]) * 1_000_000 / entry
    gross = side * (leave - entry) * 10_000 / entry
    net = gross - funding
    return row + (hit, on_time, b - a, gross, funding, net - 14, net - 30)


def coverage(model, lag, chosen, waves):
    # Map each receipt to its possible touch minutes. Cooldown prevents collisions.
    alerts = {}
    for t, side in zip(chosen.t, chosen.side):
        receipt = t + lag * M
        for lead in range(5, 30):
            alerts[receipt + lead * M] = (receipt, side)
    counts = {s: np.zeros(5, dtype=int) for s in (-1, 1)}
    for anchor, side, touch in waves:
        count = counts[side]
        count[0] += 1
        if touch not in alerts:
            count[4] += 1
        else:
            receipt, direction = alerts[touch]
            if direction != side:
                count[3] += 1
            else:
                count[1] += 1
                count[2] += int(receipt > anchor)
    counts[0] = counts[-1] + counts[1]
    return [(model, lag, side, *values) for side, values in counts.items()]


def compare(path, expected, keys):
    actual = pd.read_csv(path, usecols=list(expected.columns), keep_default_na=False,
                         na_values=[""], float_precision="round_trip")
    ref = expected.set_index(keys, verify_integrity=True).sort_index()
    got = actual.set_index(keys, verify_integrity=True).sort_index()
    require(got.index.equals(ref.index), "wrong or missing keys " + str(keys))
    largest = 0.0
    for col in ref:
        left, right = ref[col].to_numpy(), got[col].to_numpy()
        if col in BP:
            matches = np.isclose(left, right, atol=1e-8, rtol=0, equal_nan=True)
            largest = max(largest, np.nanmax(abs(left - right), initial=0))
        else:
            matches = left == right
        if not matches.all():
            i = np.flatnonzero(~matches)[0]
            raise ValueError(f"{ref.index[i]} {col} reconstructed={left[i]} file={right[i]}")
    return float(largest)


def audit(bars, arc, calls_csv, paths_csv, waves_csv, report_json):
    market, archive = sources(bars, arc)
    calls = locked(calls_csv)
    paths = pd.DataFrame((reprice(t, lag, s, *market) for t, s in zip(calls.t, calls.side)
                          for lag in (2, 5)), columns=PATH)
    eligible = archive.touch.between(TEST, END, inclusive="left")
    waves = list(archive.loc[eligible, ["anchor", "side", "touch"]].itertuples(
        index=False, name=None))
    rows, summaries = [], {}
    for model in "ABCR":
        chosen = calls if model == "R" else calls[calls[model] == 1]
        subset = paths[paths.t.isin(chosen.t)]
        both = subset.groupby("t").strict.min()
        summary = {"n": len(chosen), "strict_both": int(both.sum())}
        for lag in (2, 5):
            rows.extend(coverage(model, lag, chosen, waves))
            sample = subset[subset.lag == lag]
            summary[str(lag)] = {"missing": int(sample.gross.isna().sum()),
                                 "hits": int(sample.hit.sum()), "strict": int(sample.strict.sum()),
                                 "events": int(sample.events.sum())}
        summaries[model] = summary
    error = compare(paths_csv, paths, ["t", "lag"])
    compare(waves_csv, pd.DataFrame(rows, columns=WAVE), ["model", "lag", "side"])
    report = {
        "sources_verified": len(HASH),
        "sha256": {"calls": digest(calls_csv), "paths": digest(paths_csv),
                   "waves": digest(waves_csv)},
        "path_rows": len(paths), "wave_rows": len(rows), "waves": len(waves),
        "max_abs_bp_error": error, "models": summaries,
    }
    with report_json.open("x") as out:
        json.dump(report, out, sort_keys=True, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("bars", "arc", "calls_csv", "paths_csv", "waves_csv", "report_json"):
        parser.add_argument(arg, type=Path)
    audit(**vars(parser.parse_args()))
