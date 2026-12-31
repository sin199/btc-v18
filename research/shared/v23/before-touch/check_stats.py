"""Recompute LC05 counts, paired summaries and CIs from the locked calls and scored rows.

Run with python -B check_stats.py OUT_DIR REPORT_JSON. Requires NumPy and pandas.
No market data or model implementation is loaded.
"""
from itertools import product
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd


MINUTE = 60_000
DAY = 1440 * MINUTE
DAYS = 730
REPS = 10_000
METHODS = ("A", "B", "D", "E", "F", "G")
LAGS = (2, 5)
FLAGS = ("hit", "strict", "use", "ready", "fresh", "inside")
NETS = ("net14", "net30")
HEADER = "t,block,H,L,e,A,B,a,b,ap,am,bp,bm".split(",")
STARTS = pd.date_range("2024-12-01", periods=9, freq="3MS", tz="UTC").asi8 // 1_000_000
START, END = STARTS[0], STARTS[-1]
RECENT = STARTS[-3]
NET_ATOL = 1.01e-6   # both the row and the aggregate may have been rounded
CI_ATOL = 5.01e-7


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_csv(directory, name, required):
    file = directory / (name + ".csv")
    check(file.is_file(), f"Missing {name}.csv")
    frame = pd.read_csv(file, float_precision="round_trip", na_values=["-"])
    missing = sorted(set(required) - set(frame.columns))
    check(not missing, f"{name}: missing {missing}")
    return frame


def numbers(frame, columns, label, nullable=False):
    for name in columns:
        values = pd.to_numeric(frame[name], errors="raise")
        check(not np.isinf(values).any(), f"{label}.{name}: infinite")
        if not nullable:
            check(not values.isna().any(), f"{label}.{name}: missing")
        frame[name] = values


def unique_index(frame, keys, label):
    check(not frame[keys].isna().any().any(), f"{label}: missing key")
    check(not frame.duplicated(keys).any(), f"{label}: duplicate key")
    return frame.set_index(keys).sort_index()


def compare_index(got, expected, label):
    extra = got.difference(expected)
    missing = expected.difference(got)
    check(not len(extra) and not len(missing),
          f"{label}: {len(extra)} extra, {len(missing)} missing keys, "
          f"examples {list(extra[:1])} and {list(missing[:1])}")


def check_calls(directory):
    calls = read_csv(directory, "calls", HEADER)
    check(list(calls.columns) == HEADER, "calls: unexpected column order or additional fields")
    numbers(calls, HEADER, "calls")
    calls = calls.sort_values("t").reset_index(drop=True)
    t = calls.t.to_numpy()
    check(len(calls) and (t[0] >= START) and (t[-1] + 36 * MINUTE <= END),
          "calls: invalid test period")
    check((t % (5 * MINUTE) == 0).all(), "calls: outside five-minute grid")
    check((np.diff(t) >= 60 * MINUTE).all(), "calls: duplicate or cooling period violation")
    check(np.array_equal(calls.block, np.searchsorted(STARTS, t, side="right") + 3),
          "calls: date and block disagree")
    check(calls.e.isin([-1, 1]).all() and (calls.H > calls.L).all(),
          "calls: invalid edge or range")
    ties = {}
    for method in ("A", "B"):
        name = method.lower()
        pos, neg = calls[name + "p"], calls[name + "m"]
        expected = np.select([pos > neg, neg > pos], [1, -1], default=-calls.e)
        check(np.array_equal(calls[name], expected), f"calls: wrong {method} side or tie")
        ties[method] = int((pos == neg).sum())
        check(calls[method].isin([0, 1]).all(), f"calls: invalid {method} flags")
        strength = np.maximum(pos, neg)
        for block, subset in calls.groupby("block"):
            keep = strength[subset.index[subset[method] == 1]]
            skip = strength[subset.index[subset[method] == 0]]
            if len(skip) and len(keep):
                check(keep.min() > skip.max(),
                      f"calls: {method} flags cannot come from one inclusive threshold in block {block}")
    return calls, ties


def check_paths(directory, calls):
    keys = ["model", "lag", "t"]
    paths = read_csv(directory, "paths", [*keys, "side", *FLAGS, *NETS])
    numbers(paths, ["t", "lag", "side", *FLAGS], "paths")
    numbers(paths, NETS, "paths", nullable=True)
    check(paths[list(FLAGS)].isin([0, 1]).all().all(), "paths: invalid binary flag")
    # Construct expected clock and direction independently for each method.
    spec = {"A": ("A", calls.a), "B": ("B", calls.b), "D": ("A", calls.b),
            "E": ("B", calls.a), "F": ("A", -calls.e), "G": ("A", calls.e)}
    expect = []
    for model, (gate, side) in spec.items():
        selected = calls[gate] == 1
        for lag in LAGS:
            expect.append(pd.DataFrame(dict(model=model, lag=lag, t=calls.t[selected],
                                            side=side[selected])))
    expected = unique_index(pd.concat(expect, ignore_index=True), keys, "expected")
    scored = unique_index(paths, keys, "paths")
    compare_index(scored.index, expected.index, "paths")
    check(np.array_equal(scored.side, expected.side), "paths: wrong direction")
    check(np.array_equal(paths.ready, paths.fresh * paths.inside),
          "paths: ready != fresh and inside")
    check(np.array_equal(paths.use, paths.strict * paths.inside),
          "paths: use != strict and inside")
    check((paths.strict <= paths.hit * paths.fresh).all(), "paths: strict without hit or fresh")
    priced = paths.net14.notna()
    check(priced.equals(paths.net30.notna()), "paths: inconsistent net missingness")
    check(not paths.loc[~priced, "hit"].any(), "paths: unpriced hit")
    gap = paths.loc[priced, "net14"] - paths.loc[priced, "net30"]
    check(np.allclose(gap, 16, rtol=0, atol=NET_ATOL), "paths: fee difference")
    by_clock = paths.groupby(["t", "lag"])
    check((by_clock[["fresh", "inside", "ready"]].nunique() == 1).all().all(),
          "paths: common readiness differs between models")
    by_direction = paths.groupby(["t", "lag", "side"])
    check((by_direction[["hit", "strict", "use", *NETS]].nunique(dropna=False) == 1).all().all(),
          "paths: different results on same clock and side")
    distinct = paths.drop_duplicates(["t", "lag", "side"])
    check((distinct.groupby(["t", "lag"]).hit.sum() <= 1).all(),
          "paths: both directions marked hit")
    common = (paths.net14 + 14) * paths.side
    spread = common.groupby([paths.t, paths.lag])
    check((spread.count() == by_clock.size() * (spread.count() > 0)).all(),
          "paths: price missingness differs by direction")
    check(((spread.max() - spread.min()).dropna() <= NET_ATOL).all(),
          "paths: opposite pre-fee returns disagree")
    paths = scored.reset_index()
    both = paths.groupby(["model", "t"])[["hit", "use"]].transform("min")
    paths[["both", "joint"]] = both
    paths["missing"] = paths.net14.isna().astype(int)
    return paths


def compare_numeric(got, expected, tolerance, label):
    got, expected = np.asarray(got, dtype=float), np.asarray(expected, dtype=float)
    same = np.isclose(got, expected, rtol=0, atol=tolerance, equal_nan=True)
    if not same.all():
        i = np.where(~same)[0][0]
        raise ValueError(f"{label}: row {i}, got {got[i]}, expected {expected[i]}")
    present = np.isfinite(expected)
    return float(np.max(np.abs(got[present] - expected[present]), initial=0.0))


def check_summary(directory, paths, name):
    keys = ["model", "lag", "side"]
    counts = ["n", "hits", "strict", "use", "ready", "both", "joint"]
    table = read_csv(directory, name, [*keys, *counts, *NETS])
    counts.extend(c for c in ("fresh", "inside", "missing") if c in table)
    numbers(table, ["lag", "side", *counts], name)
    numbers(table, NETS, name, nullable=True)
    got = unique_index(table, keys, name)
    grid = pd.MultiIndex.from_product([METHODS, LAGS, (0, 1, -1)], names=keys)
    selected = pd.concat([paths, paths.assign(side=0)], ignore_index=True)
    grouped = selected.groupby(keys)
    expected = grouped[[*FLAGS, "both", "joint", "missing"]].sum().rename(columns={"hit":"hits"})
    expected["n"] = grouped.size()
    expected = expected.reindex(grid, fill_value=0)
    expected[list(NETS)] = grouped[list(NETS)].mean()
    compare_index(got.index, expected.index, name)
    expected = expected.reindex(got.index)
    for column in counts:
        compare_numeric(got[column], expected[column], 0, name + "." + column)
    diff = max(compare_numeric(got[c], expected[c], NET_ATOL, name + "." + c) for c in NETS)
    return dict(rows=len(got), counts=counts, max_abs_net_error=diff)


def intervals(paths):
    # Daily sums include the entire calendar, even on days with no selected rows.
    check(START + DAYS * DAY == END, "unexpected calendar length")
    daily = np.zeros((DAYS, len(METHODS), len(LAGS), 3), dtype=np.int64)
    for i, model in enumerate(METHODS):
        for j, lag in enumerate(LAGS):
            part = paths.loc[(paths.model == model) & (paths.lag == lag)]
            days = ((part.t.to_numpy() - START) // DAY).astype(np.int64)
            np.add.at(daily[:, i, j, 0], days, 1)
            np.add.at(daily[:, i, j, 1], days, part.hit.to_numpy(dtype=np.int64))
            np.add.at(daily[:, i, j, 2], days, part.use.to_numpy(dtype=np.int64))
    total = daily.sum(axis=0)
    full, tail = divmod(DAYS, 7)
    starts = np.random.default_rng(2405).integers(DAYS, size=(REPS, full + 1))
    # Sum 104 complete seven-day windows, then the first two days of the last.
    windows = np.zeros_like(daily)
    for offset in range(7):
        windows += np.roll(daily, -offset, axis=0)
        if offset + 1 == tail:
            draws = windows[starts[:, -1]].copy()
    for column in starts[:, :full].T:
        draws += windows[column]
    with np.errstate(invalid="ignore", divide="ignore"):
        rates = total[..., 1:] / total[..., :1]
        boot = draws[..., 1:] / draws[..., :1]
    rows = []
    for j, lag in enumerate(LAGS):
        for k, metric in enumerate(("hit", "use")):
            for i, model in enumerate(METHODS):
                contrast = "A" if i == 0 else "A-" + model
                estimate = rates[0, j, k] - (rates[i, j, k] if i else 0)
                values = boot[:, 0, j, k] - (boot[:, i, j, k] if i else 0)
                valid = values[np.isfinite(values)]
                lo, hi = (np.quantile(valid, [.025, .975], method="linear") if len(valid)
                          else (np.nan, np.nan))
                rows.append(dict(lag=lag, metric=metric, contrast=contrast, estimate=estimate,
                                 lo=lo, hi=hi, empty=REPS - len(valid)))
    return pd.DataFrame(rows)


def check_intervals(directory, paths):
    keys = ["lag", "metric", "contrast"]
    fields = ["estimate", "lo", "hi"]
    table = read_csv(directory, "intervals", keys + fields)
    numbers(table, ["lag"], "intervals")
    numbers(table, fields, "intervals", nullable=True)
    got = unique_index(table, keys, "intervals")
    expected = unique_index(intervals(paths), keys, "expected intervals")
    compare_index(got.index, expected.index, "intervals")
    diff = max(compare_numeric(got[c], expected[c], CI_ATOL, "intervals." + c) for c in fields)
    for c in ("empty", "empty_draws"):
        if c in got:
            compare_numeric(got[c], expected["empty"], 0, "intervals." + c)
    omitted = {f"{lag}/{metric}/{contrast}": int(count)
               for (lag, metric, contrast), count in expected["empty"].items() if count}
    return dict(rows=len(got), days=DAYS, replicates=REPS, max_abs_error=diff,
                empty_draws_by_contrast=omitted)


def verify(directory):
    calls, ties = check_calls(directory)
    paths = check_paths(directory, calls)
    return dict(ok=True, calls=len(calls), selected={m: int(calls[m].sum()) for m in ("A", "B")},
                ties=ties, paths=len(paths),
                summary=check_summary(directory, paths, "summary"),
                recent=check_summary(directory, paths[paths.t >= RECENT], "recent"),
                intervals=check_intervals(directory, paths))


def main():
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python -B check_stats.py OUT_DIR REPORT_JSON")
    try:
        report = verify(Path(sys.argv[1]))
    except Exception as error:
        report = dict(ok=False, error=type(error).__name__ + ": " + str(error))
    Path(sys.argv[2]).write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if not report["ok"]:
        raise SystemExit(report["error"])


if __name__ == "__main__":
    main()
