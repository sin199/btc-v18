"""Recompute LC06 counts, paired summaries, ceilings and CIs from the locked calls and scored rows.

Run with python -B check_stats.py OUT_DIR REPORT_JSON. Requires NumPy and pandas.
No market data or model implementation is loaded.
"""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd


MINUTE = 60_000
DAY = 1440 * MINUTE
DAYS = 730
REPS = 10_000
METHODS = ("V", "A", "D", "F", "G", "U", "S")
LAGS = (2, 5)
FLAGS = ("hit", "strict", "use", "ready", "fresh", "inside")
NETS = ("gross", "funding", "net14", "net30")
HEADER = "t,block,H,L,e,A,D,F,G,U,V,S,u_score,v_score,fallback".split(",")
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
    numbers(calls, HEADER[:-3] + ["fallback"], "calls")
    numbers(calls, ["u_score", "v_score"], "calls", nullable=True)
    check(len(calls) == 670, "calls: expected 670 alarms")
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
    check(calls[list(METHODS)].isin([-1, 1]).all().all(), "calls: invalid direction")
    check(calls.G.equals(calls.e) and (calls.F == -calls.e).all(), "calls: wrong edge rules")
    check(calls.fallback.isin([0, 1]).all(), "calls: invalid fallback flag")
    for method in ("U", "V"):
        score = calls[method.lower() + "_score"]
        check(score.isna().equals(calls.fallback == 1), f"calls: {method} score missingness")
        check(score.equals(score.round(10)), f"calls: {method} score precision")
        side = np.select([score > 0, score < 0], [1, -1], default=calls.A)
        check(np.array_equal(calls[method], side), f"calls: wrong {method} side or fallback")
    check(np.array_equal(calls.S, np.where((calls.U == 1) & (calls.V == 1), 1, calls.A)),
          "calls: wrong S direction")
    return calls


def check_paths(directory, calls):
    keys = ["model", "lag", "t"]
    fields = ["t", "lag", "side", *FLAGS, "actual", "both", "joint"]
    paths = read_csv(directory, "paths", ["model", *fields, *NETS, "events"])
    numbers(paths, fields, "paths")
    numbers(paths, [*NETS, "events"], "paths", nullable=True)
    check(paths[list(FLAGS)].isin([0, 1]).all().all(), "paths: invalid binary flag")
    check(paths.actual.isin([-1, 0, 1]).all(), "paths: invalid actual")
    expected = pd.MultiIndex.from_product([METHODS, LAGS, calls.t], names=keys)
    scored = unique_index(paths, keys, "paths")
    compare_index(scored.index, expected, "paths")
    for model in METHODS:
        for lag in LAGS:
            check(np.array_equal(scored.loc[(model, lag), "side"], calls[model]),
                  f"paths: wrong {model} direction at {lag}")
    check(np.array_equal(paths.hit, paths.side == paths.actual), "paths: hit disagrees with actual")
    check(np.array_equal(paths.ready, paths.fresh * paths.inside),
          "paths: ready != fresh and inside")
    check(np.array_equal(paths.use, paths.strict * paths.inside),
          "paths: use != strict and inside")
    check((paths.strict <= paths.hit * paths.fresh).all(), "paths: strict without hit or fresh")
    priced = paths.net14.notna()
    for c in NETS:
        check(priced.equals(paths[c].notna()), f"paths: inconsistent {c} missingness")
    check((paths.loc[~priced, "actual"] == 0).all(), "paths: unpriced nonzero outcome")
    check(not paths.loc[~priced, "hit"].any(), "paths: unpriced hit")
    gap = paths.loc[priced, "net14"] - paths.loc[priced, "net30"]
    check(np.allclose(gap, 16, rtol=0, atol=NET_ATOL), "paths: fee difference")
    by_clock = paths.groupby(["t", "lag"])
    check((by_clock[["actual", "fresh", "inside", "ready"]].nunique() == 1).all().all(),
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
    check(np.array_equal(paths[["both", "joint"]], both), "paths: paired outcome mismatch")
    paths["ready_hits"] = paths.hit * paths.ready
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
    keys = ["model", "lag"]
    counts = ["n", "hits", "strict", "use", "ready", "both", "joint", "fresh",
              "inside", "ready_hits", "missing", "events"]
    if name == "month":
        keys.append("month")
        counts.append("longs")
        times = pd.to_datetime(paths.t, unit="ms", utc=True)
        selected = paths.assign(month=times.dt.strftime("%Y-%m"), longs=(paths.side == 1))
        groups = pd.date_range("2024-12-01", periods=24, freq="MS").strftime("%Y-%m")
    else:
        keys.append("side")
        selected = pd.concat([paths, paths.assign(side=0)], ignore_index=True)
        groups = (0, 1, -1)
    table = read_csv(directory, name, [*keys, *counts, "accuracy", *NETS])
    numbers(table, [c for c in keys[1:] + counts if c != "month"], name)
    numbers(table, ["accuracy", *NETS], name, nullable=True)
    got = unique_index(table, keys, name)
    grid = pd.MultiIndex.from_product([METHODS, LAGS, groups], names=keys)
    grouped = selected.rename(columns={"hit": "hits"}).groupby(keys)
    expected = grouped[counts[1:]].sum().reindex(grid, fill_value=0)
    expected["n"] = grouped.size().reindex(grid, fill_value=0)
    expected["accuracy"] = expected.hits / expected.n
    expected[list(NETS)] = grouped[list(NETS)].mean()
    compare_index(got.index, expected.index, name)
    expected = expected.reindex(got.index)
    for column in counts:
        compare_numeric(got[column], expected[column], 0, name + "." + column)
    compare_numeric(got.accuracy, expected.accuracy, CI_ATOL, name + ".accuracy")
    diff = max(compare_numeric(got[c], expected[c], NET_ATOL, name + "." + c) for c in NETS)
    return dict(rows=len(got), counts=counts, max_abs_bp_error=diff)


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
    starts = np.random.default_rng(2406).integers(DAYS, size=(REPS, full + 1))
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
                contrast = "V" if i == 0 else "V-" + model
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
    compare_numeric(got["empty"], expected["empty"], 0, "intervals.empty")
    omitted = {f"{lag}/{metric}/{contrast}": int(count)
               for (lag, metric, contrast), count in expected["empty"].items() if count}
    return dict(rows=len(got), days=DAYS, replicates=REPS, max_abs_error=diff,
                empty_draws_by_contrast=omitted)


def check_flips(directory, calls, paths):
    keys = ["lag", "metric", "contrast", "original"]
    counts = ["n", "flips", "gained", "lost", "net"]
    table = read_csv(directory, "flips", keys + counts)
    numbers(table, ["lag", "original", *counts], "flips")
    got = unique_index(table, keys, "flips")
    sides = calls.set_index("t")
    rows = []
    for lag in LAGS:
        for metric in ("hit", "use"):
            wide = paths[paths.lag == lag].pivot(index="t", columns="model", values=metric)
            for contrast in ("U-A", "V-A", "S-A", "V-U"):
                new, old = contrast.split("-")
                changed = sides[new] != sides[old]
                change = wide[new] - wide[old]
                for original in (0, 1, -1):
                    active = (sides.A == original) | (original == 0)
                    rows.append((lag, metric, contrast, original, active.sum(),
                                 changed[active].sum(), (change[active] > 0).sum(),
                                 (change[active] < 0).sum(), change[active].sum()))
    expected = unique_index(pd.DataFrame(rows, columns=keys + counts), keys, "expected flips")
    compare_index(got.index, expected.index, "flips")
    for column in counts:
        compare_numeric(got[column], expected[column], 0, "flips." + column)
    return dict(rows=len(got))


def best_min(actual, baseline, flexible):
    # A fixed row contributes its realized wins. On a flexible row, both
    # nonzero outcomes can be taken together unless the signs oppose.
    opposing = flexible & (actual[:, 0] * actual[:, 1] == -1)
    wins = np.where(flexible[:, None], actual != 0, actual == baseline[:, None])
    fast, slow = wins[~opposing].sum(axis=0)
    split = opposing.sum()
    # Each opposing row awards one win to either lag. A target m needs
    # max(0, m-fast) + max(0, m-slow) <= split.
    return int(min(fast + split, slow + split, (fast + slow + split) // 2))


def check_ceiling(directory, calls, paths):
    table = read_csv(directory, "ceiling", ["pool", "n", "max_min"])
    numbers(table, ["n", "max_min"], "ceiling")
    got = unique_index(table, ["pool"], "ceiling")
    actual = paths[paths.model == "A"].pivot(index="t", columns="lag", values="actual")
    actual = actual.loc[calls.t, list(LAGS)].to_numpy()
    baseline = calls.A.to_numpy()
    pools = {p: (calls[list(p)].to_numpy() != baseline[:, None]).any(axis=1)
             for p in ("AS", "AUV", "ADUV")}
    pools["shorts"] = baseline == -1
    pools["any"] = np.ones(len(calls), dtype=bool)
    compare_index(got.index, pd.Index(pools.keys()), "ceiling")
    bounds = {p: best_min(actual, baseline, flex) for p, flex in pools.items()}
    for pool, bound in bounds.items():
        check(got.loc[pool, "n"] == len(calls), f"ceiling: incorrect {pool} denominator")
        check(got.loc[pool, "max_min"] == bound, f"ceiling: expected {pool} bound {bound}")
    return bounds


def verify(directory):
    calls = check_calls(directory)
    paths = check_paths(directory, calls)
    return dict(ok=True, calls=len(calls), fallback=int(calls.fallback.sum()), paths=len(paths),
                summary=check_summary(directory, paths, "summary"),
                recent=check_summary(directory, paths[paths.t >= RECENT], "recent"),
                month=check_summary(directory, paths, "month"),
                flips=check_flips(directory, calls, paths),
                intervals=check_intervals(directory, paths),
                ceiling=check_ceiling(directory, calls, paths))


def main():
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python -B check_stats.py OUT_DIR REPORT_JSON")
    try:
        report = verify(Path(sys.argv[1]))
    except Exception as error:
        detail = str(error) if isinstance(error, (ValueError, KeyError)) else "verification failed"
        detail = detail.replace(str(Path(sys.argv[1]).resolve()), "OUT_DIR")
        report = dict(ok=False, error=type(error).__name__ + ": " + detail)
    Path(sys.argv[2]).write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if not report["ok"]:
        raise SystemExit(report["error"])


if __name__ == "__main__":
    main()
