"""Recompute LC09 counts, paired summaries, early waves and CIs from the locked calls and scored rows.

Run with python -B check_stats.py OUT_DIR WAVE_CSV_GZ REPORT_JSON. Requires NumPy and pandas.
Only the original wave file is read beyond the evidence tables. Adapted from LC08.
No scoring or forecasting code is imported.
"""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd


MINUTE = 60_000
DAY = 1440 * MINUTE
DAYS = 730
REPS = 10_000
METHODS = tuple("APJMSODFG")
SWITCHES = ("J-O", "J-D", "J-F", "J-G", "S-A")
CONTRASTS = ("J", "J-A", "J-P", "P-A", "M-J", *SWITCHES)
SIDES = (0, 1, -1)
WAVES = 10_314
LAGS = (2, 5)
FLAGS = ("hit", "strict", "use", "ready", "fresh", "inside")
NETS = ("gross", "funding", "net14", "net30")
HEADER = "t,block,H,L,e,a,b,p,j,ap,am,bp,bm,pp,pm,jp,jm,A,P,J,M".split(",")
STARTS = np.array([d.value // 1_000_000 for d in
                   pd.date_range("2024-12-01", periods=9, freq="3MS", tz="UTC")])
START, END = STARTS[0], STARTS[-1]
RECENT = STARTS[-3]
NET_ATOL = 1e-10
CI_ATOL = 1e-10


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
    t = calls.t.to_numpy()
    check(len(t) and (t[0] >= START) and (t[-1] + 36 * MINUTE <= END),
          "calls: invalid test period")
    check((t % (5 * MINUTE) == 0).all() and (np.diff(t) >= 60 * MINUTE).all(),
          "calls: overlaps or outside five-minute grid")
    check(np.array_equal(calls.block, np.searchsorted(STARTS, t, side="right") + 3),
          "calls: date and block disagree")
    check(calls.e.isin([-1, 1]).all() and (calls.H > calls.L).all(),
          "calls: invalid edge or range")
    check(calls[list("APJM")].isin([0, 1]).all().all(), "calls: invalid selection flag")
    check(len(calls) == 12_135 and calls.A.sum() == 670, "calls: wrong baseline totals")
    for rule in "abpj":
        diff = calls[rule + "p"] - calls[rule + "m"]
        check(np.array_equal(calls[rule], np.where(diff == 0, -calls.e, np.sign(diff))),
              f"calls: wrong {rule} direction")
    for block, frame in calls.groupby("block"):
        for gate in "APJM":
            if gate == "M":
                score = (frame.jp - frame.jm).abs().round(10)
            else:
                rule = gate.lower()
                score = frame[[rule + "p", rule + "m"]].max(axis=1)
            passed = frame[gate] == 1
            if passed.any() and not passed.all():
                check(score[passed].min() > score[~passed].max(),
                      f"calls: {gate} inconsistent with score in block {block}")
    return calls


def sent_calls(calls, model):
    clock, rule = {"A": "Aa", "P": "Pp", "J": "Jj", "M": "Mj", "S": "Aj",
                   "O": "Ja", "D": "Jb", "F": "Je", "G": "Je"}[model]
    mask = calls[clock] == 1
    return calls.t[mask].to_numpy(), calls[rule][mask].to_numpy() * (-1 if model == "F" else 1)


def check_paths(directory, calls):
    keys = ["model", "lag", "t"]
    fields = ["t", "lag", "side", *FLAGS, "actual", "both", "joint", "first", "buffer"]
    paths = read_csv(directory, "paths", ["model", *fields, *NETS, "events"])
    numbers(paths, fields, "paths")
    numbers(paths, [*NETS, "events"], "paths", nullable=True)
    check(paths[list(FLAGS)].isin([0, 1]).all().all(), "paths: invalid binary flag")
    check(paths.actual.isin([-1, 0, 1]).all(), "paths: invalid actual")
    scored = unique_index(paths, keys, "paths")
    expected = []
    for model in METHODS:
        times, sides = sent_calls(calls, model)
        for lag in LAGS:
            expected.extend((model, lag, t, side) for t, side in zip(times, sides))
    baseline = pd.DataFrame(expected, columns=keys + ["side"]).set_index(keys).sort_index()
    compare_index(scored.index, baseline.index, "paths")
    check(np.array_equal(scored.side, baseline.side), "paths: wrong direction or send time")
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
    check((by_clock[["actual", "fresh", "inside", "ready", "first"]].nunique() == 1).all().all(),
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
    paired_first = paths.groupby(["model", "t"])["first"].transform("min")
    check(np.array_equal(paths.buffer, (paired_first >= 6) & (both.use == 1)),
          "paths: buffered paired outcome mismatch")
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
    counts = ["n", "hits", "strict", "use", "ready", "both", "joint", "buffer", "fresh",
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
        groups = SIDES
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


def check_switches(directory, paths):
    keys = ["contrast", "lag"]
    counts = ["n", "flip", "both_right", "fixed", "spoiled", "both_wrong"]
    got = unique_index(read_csv(directory, "switch", keys + counts), keys, "switch")
    expected = []
    for lag in LAGS:
        single = paths.loc[paths.lag == lag]
        for contrast in SWITCHES:
            new, old = contrast.split("-")
            a = single[single.model == new].set_index("t")
            b = single[single.model == old].set_index("t")
            compare_index(a.index, b.index, contrast)
            both = pd.crosstab(a.hit, b.hit).reindex(index=[0, 1], columns=[0, 1], fill_value=0)
            flip = (a.side != b.side).sum()
            expected.append((contrast, lag, len(a), flip, both.at[1, 1], both.at[1, 0],
                             both.at[0, 1], both.at[0, 0]))
    expected = pd.DataFrame(expected, columns=keys + counts).set_index(keys).sort_index()
    compare_index(got.index, expected.index, "switch")
    for column in counts:
        compare_numeric(got[column], expected[column], 0, "switch." + column)
    return dict(rows=len(got))


def reference_waves(path):
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    check(digest == "1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d",
          "waves: unexpected archive")
    wave = pd.read_csv(path, usecols=["touch", "side", "anchor"], compression="gzip")
    wave = wave[(wave.touch >= START) & (wave.touch < END)].sort_values("touch")
    check(len(wave) == WAVES and wave.touch.is_unique,
          "waves: bad count or duplicate")
    check(wave.side.isin([-1, 1]).all() and (wave.anchor <= wave.touch).all(),
          "waves: invalid side or anchor")
    return wave


def early_waves(calls, model, lag, wave):
    # A one-hour cooldown makes the latest eligible receipt the only
    # possible match. Query from each wave, even at segment boundaries.
    sent, direction = sent_calls(calls, model)
    received = sent + lag * MINUTE
    touch = wave.touch.to_numpy()
    cutoff = np.minimum(wave.anchor.to_numpy(), touch - 5 * MINUTE)
    pos = np.searchsorted(received, cutoff, side="right") - 1
    k = np.flatnonzero(pos >= 0)
    i = pos[k]
    ok = ((touch[k] <= received[i] + 29 * MINUTE) &
          (wave.side.to_numpy()[k] == direction[i]))
    return touch[k[ok]]


def intervals(paths, wave, calls):
    # Daily sums include the entire calendar, even on days with no selected rows.
    check(START + DAYS * DAY == END, "unexpected calendar length")
    daily = np.zeros((DAYS, len(METHODS), len(LAGS), 7), dtype=np.int64)
    for i, model in enumerate(METHODS):
        for j, lag in enumerate(LAGS):
            part = paths.loc[(paths.model == model) & (paths.lag == lag)]
            days = ((part.t.to_numpy() - START) // DAY).astype(np.int64)
            np.add.at(daily[:, i, j, 0], days, 1)
            np.add.at(daily[:, i, j, 1], days, part.hit.to_numpy(dtype=np.int64))
            np.add.at(daily[:, i, j, 2], days, part.use.to_numpy(dtype=np.int64))
            np.add.at(daily[:, i, j, 5], days, part.joint.to_numpy(dtype=np.int64))
            np.add.at(daily[:, i, j, 6], days, part.buffer.to_numpy(dtype=np.int64))
            early = early_waves(calls, model, lag, wave)
            np.add.at(daily[:, i, j, 3], (wave.touch.to_numpy() - START) // DAY, 1)
            np.add.at(daily[:, i, j, 4], (early - START) // DAY, 1)
    total = daily.sum(axis=0)
    full, tail = divmod(DAYS, 7)
    starts = np.random.default_rng(2409).integers(DAYS, size=(REPS, full + 1))
    # Sum 104 complete seven-day windows, then the first two days of the last.
    windows = np.zeros_like(daily)
    for offset in range(7):
        windows += np.roll(daily, -offset, axis=0)
        if offset + 1 == tail:
            draws = windows[starts[:, -1]].copy()
    for column in starts[:, :full].T:
        draws += windows[column]
    with np.errstate(invalid="ignore", divide="ignore"):
        rates = total[..., [1, 2, 4, 5, 6]] / total[..., [0, 0, 3, 0, 0]]
        boot = draws[..., [1, 2, 4, 5, 6]] / draws[..., [0, 0, 3, 0, 0]]
    rows = []
    for j, lag in enumerate(LAGS):
        for k, metric in enumerate(("hit", "use", "early", "joint", "buffer")):
            if lag == 5 and metric in ("joint", "buffer"):
                continue
            for contrast in CONTRASTS:
                new, _, old = contrast.partition("-")
                i = METHODS.index(new)
                estimate = rates[i, j, k]
                values = boot[:, i, j, k]
                if old:
                    ref = METHODS.index(old)
                    estimate -= rates[ref, j, k]
                    values = values - boot[:, ref, j, k]
                valid = values[np.isfinite(values)]
                lo, hi = (np.quantile(valid, [.025, .975], method="linear") if len(valid)
                          else (np.nan, np.nan))
                rows.append(dict(lag=lag, metric=metric, contrast=contrast, estimate=estimate,
                                 lo=lo, hi=hi, empty=REPS - len(valid)))
    return pd.DataFrame(rows)


def check_intervals(directory, paths, wave, calls):
    keys = ["lag", "metric", "contrast"]
    fields = ["estimate", "lo", "hi"]
    table = read_csv(directory, "intervals", keys + fields + ["empty"])
    numbers(table, ["lag", "empty"], "intervals")
    numbers(table, fields, "intervals", nullable=True)
    got = unique_index(table, keys, "intervals")
    expected = unique_index(intervals(paths, wave, calls), keys, "expected intervals")
    compare_index(got.index, expected.index, "intervals")
    diff = max(compare_numeric(got[c], expected[c], CI_ATOL, "intervals." + c) for c in fields)
    compare_numeric(got["empty"], expected["empty"], 0, "intervals.empty")
    omitted = {f"{lag}/{metric}/{contrast}": int(count)
               for (lag, metric, contrast), count in expected["empty"].items() if count}
    return dict(rows=len(got), days=DAYS, replicates=REPS, max_abs_error=diff,
                empty_draws_by_contrast=omitted)


def verify(directory, wave_path):
    calls = check_calls(directory)
    paths = check_paths(directory, calls)
    wave = reference_waves(wave_path)
    return dict(ok=True, calls=len(calls), unique_waves=len(wave),
                sends={model: len(sent_calls(calls, model)[0]) for model in METHODS},
                paths=len(paths), summary=check_summary(directory, paths, "summary"),
                recent=check_summary(directory, paths[paths.t >= RECENT], "recent"),
                month=check_summary(directory, paths, "month"),
                switches=check_switches(directory, paths),
                intervals=check_intervals(directory, paths, wave, calls))


def main():
    if len(sys.argv) != 4:
        raise SystemExit("Usage: python -B check_stats.py OUT_DIR WAVE_CSV_GZ REPORT_JSON")
    report = verify(Path(sys.argv[1]), Path(sys.argv[2]))
    with Path(sys.argv[3]).open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
