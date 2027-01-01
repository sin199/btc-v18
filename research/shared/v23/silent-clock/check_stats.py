"""Recompute LC08 counts, paired summaries, wave attribution and CIs from the locked calls and scored rows.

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
METHODS = ("A", "E", "C", "D", "F", "G")
CONTRASTS = ("C-A", "C-E", "E-A")
SIDES = (0, 1, -1)
WAVES = 10_314
LAGS = (2, 5)
FLAGS = ("hit", "strict", "use", "ready", "fresh", "inside")
NETS = ("gross", "funding", "net14", "net30")
HEADER = "t,block,H,L,e,K,a,b,ap,am,bp,bm,old,new,A,E,C".split(",")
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
    calls = calls.sort_values("t").reset_index(drop=True)
    t = calls.t.to_numpy()
    check(len(t) and (t[0] >= START) and (t[-1] + 36 * MINUTE <= END),
          "calls: invalid test period")
    check((t % (5 * MINUTE) == 0).all() and (np.diff(t) > 0).all(),
          "calls: duplicate or outside five-minute grid")
    check(np.array_equal(calls.block, np.searchsorted(STARTS, t, side="right") + 3),
          "calls: date and block disagree")
    check(calls.e.isin([-1, 1]).all() and (calls.H > calls.L).all(),
          "calls: invalid edge or range")
    check(calls[["K", "old", "new", "A", "E", "C"]].isin([0, 1]).all().all(),
          "calls: invalid send or selection flag")
    check(calls.K.sum() == 12_135 and calls.A.sum() == 670, "calls: wrong baseline totals")
    check(np.array_equal(calls.A, calls.K * calls.old), "calls: wrong A selection")
    for rule in ("a", "b"):
        diff = calls[rule + "p"] - calls[rule + "m"]
        check(np.array_equal(calls[rule], np.where(diff == 0, -calls.e, np.sign(diff))),
              f"calls: wrong {rule} direction")
    for block, frame in calls.groupby("block"):
        score = frame[["ap", "am"]].max(axis=1)
        for cut in ("old", "new"):
            passed = frame[cut] == 1
            if passed.any() and not passed.all():
                check(score[passed].min() > score[~passed].max(),
                      f"calls: {cut} inconsistent with score in block {block}")
    # A prior K can suppress candidates only during the first hour of the test.
    for mark, passed in (("K", np.ones(len(t), dtype=bool)),
                         ("E", calls.old == 1), ("C", calls.new == 1)):
        selected = t[calls[mark] == 1]
        check((np.diff(selected) >= 60 * MINUTE).all(), f"calls: {mark} overlaps")
        check(passed[calls[mark] == 1].all(), f"calls: ineligible {mark}")
        dropped = t[passed & (calls[mark] == 0)]
        prev = np.searchsorted(selected, dropped) - 1
        check(((dropped[prev < 0] < START + 60 * MINUTE) & (mark == "K")).all(),
              f"calls: missing initial {mark}")
        check((dropped[prev >= 0] - selected[prev[prev >= 0]] < 60 * MINUTE).all(),
              f"calls: unexplained {mark} suppression")
    return calls


def sent_calls(calls, model):
    mask = calls[model if model in ("A", "E") else "C"] == 1
    rule = {"D": "b", "F": "e", "G": "e"}.get(model, "a")
    return calls.t[mask].to_numpy(), calls[rule][mask].to_numpy() * (-1 if model == "F" else 1)


def check_paths(directory, calls):
    keys = ["model", "lag", "t"]
    fields = ["t", "lag", "side", *FLAGS, "actual", "both", "joint"]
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


def check_wave_flags(directory, calls):
    keys = ["model", "lag", "touch"]
    fields = ["side", "anchor", "receipt", "status", "reason"]
    flags = read_csv(directory, "wave_flags", keys + fields)
    numbers(flags, ["lag", "touch", "side", "anchor", "receipt"], "wave_flags")
    indexed = unique_index(flags, keys, "wave_flags")
    wave = flags[["touch", "side", "anchor"]].drop_duplicates().sort_values("touch")
    check(len(wave) == WAVES and wave.touch.is_unique, "wave_flags: inconsistent waves")
    check(wave.side.isin([-1, 1]).all() and (wave.anchor <= wave.touch).all(),
          "wave_flags: invalid side or anchor")
    touch = wave.touch.to_numpy()
    check(START <= touch[0] and touch[-1] < END, "wave_flags: touch outside test")
    grid = pd.MultiIndex.from_product([METHODS, LAGS, touch], names=keys)
    compare_index(indexed.index, grid, "wave_flags")
    raw = calls.t.to_numpy()
    occupied = calls.loc[calls.K == 1, ["t", "A"]]
    for lag in LAGS:
        # Invert nominal delivery windows to work with send times throughout.
        left = touch - (29 + lag) * MINUTE
        right = touch - (5 + lag) * MINUTE
        any_raw = np.searchsorted(raw, left) < np.searchsorted(raw, right, side="right")
        for model in METHODS:
            sent, direction = sent_calls(calls, model)
            first = np.searchsorted(sent, left)
            heard = first < np.searchsorted(sent, right, side="right")
            receipt = np.zeros(len(wave), dtype=np.int64)
            receipt[heard] = sent[first[heard]] + lag * MINUTE
            matched = np.zeros(len(wave), dtype=bool)
            matched[heard] = direction[first[heard]] == wave.side.to_numpy()[heard]
            status = np.select([~heard, ~matched, receipt > wave.anchor.to_numpy()],
                               ["silent", "wrong", "late"], default="early")
            cut = "old" if model in ("A", "E") else "new"
            eligible = raw[calls[cut] == 1]
            i = np.searchsorted(eligible, left)
            passed = i < np.searchsorted(eligible, right, side="right")
            reason = np.select([heard, ~any_raw, ~passed], ["none", "structure", "score"],
                               default="cooldown")
            if model == "A":
                blocked = np.flatnonzero(~heard & passed)
                # An occupant before the test could not send a test alarm.
                k = np.searchsorted(occupied.t.to_numpy(), eligible[i[blocked]]) - 1
                hidden = (k < 0) | (occupied.A.to_numpy()[k] == 0)
                reason[blocked[hidden]] = "hidden"
            group = indexed.loc[(model, lag)]
            for name, expected in (("receipt", receipt), ("status", status), ("reason", reason)):
                mismatch = np.flatnonzero(group[name].to_numpy() != expected)
                if len(mismatch):
                    row = mismatch[0]
                    raise ValueError(f"wave_flags: {model}/{lag}/{touch[row]} {name} "
                                     f"got {group[name].iloc[row]}, expected {expected[row]}")
    return flags


def compare_counts(directory, name, keys, rows, counts):
    columns = keys + counts
    frame = read_csv(directory, name, columns)
    numbers(frame, ["lag", "side", *counts], name)
    got = unique_index(frame, keys, name)
    expected = unique_index(pd.DataFrame(rows, columns=columns), keys, "expected " + name)
    compare_index(got.index, expected.index, name)
    for column in counts:
        compare_numeric(got[column], expected[column], 0, name + "." + column)
    return dict(rows=len(got))


def check_waves(directory, flags):
    waves, funnel, transitions = [], [], []
    reasons = ["structure", "score", "hidden", "cooldown"]
    for lag in LAGS:
        for side in SIDES:
            selected = flags[(flags.lag == lag) & ((flags.side == side) | (side == 0))]
            for model, part in selected.groupby("model"):
                key = (model, lag, side, len(part))
                early, late, wrong, silent = [(part.status == tag).sum()
                                              for tag in ("early", "late", "wrong", "silent")]
                waves.append((*key, early + late, late, wrong, silent))
                causes = [(part.reason == tag).sum() for tag in reasons]
                check(sum(causes) == silent, "funnel: nonexhaustive causes")
                funnel.append((*key, *causes, wrong, late, early))
            timely = selected.pivot(index="touch", columns="model", values="status") == "early"
            for contrast in CONTRASTS:
                new, old = contrast.split("-")
                retained = (timely[new] & timely[old]).sum()
                gained = (timely[new] & ~timely[old]).sum()
                lost = (~timely[new] & timely[old]).sum()
                transitions.append((contrast, lag, side, retained, gained, lost, gained - lost))
    keys = ["model", "lag", "side"]
    return dict(
        waves=compare_counts(directory, "waves", keys, waves,
                             ["waves", "caught", "late", "wrong", "silent"]),
        funnel=compare_counts(directory, "funnel", keys, funnel,
                              ["waves", *reasons, "wrong", "late", "early"]),
        transitions=compare_counts(directory, "transitions", ["contrast", "lag", "side"],
                                   transitions, ["retained", "gained", "lost", "net"]))


def intervals(paths, flags):
    # Daily sums include the entire calendar, even on days with no selected rows.
    check(START + DAYS * DAY == END, "unexpected calendar length")
    daily = np.zeros((DAYS, len(METHODS), len(LAGS), 5), dtype=np.int64)
    for i, model in enumerate(METHODS):
        for j, lag in enumerate(LAGS):
            part = paths.loc[(paths.model == model) & (paths.lag == lag)]
            days = ((part.t.to_numpy() - START) // DAY).astype(np.int64)
            np.add.at(daily[:, i, j, 0], days, 1)
            np.add.at(daily[:, i, j, 1], days, part.hit.to_numpy(dtype=np.int64))
            np.add.at(daily[:, i, j, 2], days, part.use.to_numpy(dtype=np.int64))
            waves = flags.loc[(flags.model == model) & (flags.lag == lag)]
            days = ((waves.touch.to_numpy() - START) // DAY).astype(np.int64)
            np.add.at(daily[:, i, j, 3], days, 1)
            np.add.at(daily[:, i, j, 4], days, (waves.status == "early").to_numpy())
    total = daily.sum(axis=0)
    full, tail = divmod(DAYS, 7)
    starts = np.random.default_rng(2408).integers(DAYS, size=(REPS, full + 1))
    # Sum 104 complete seven-day windows, then the first two days of the last.
    windows = np.zeros_like(daily)
    for offset in range(7):
        windows += np.roll(daily, -offset, axis=0)
        if offset + 1 == tail:
            draws = windows[starts[:, -1]].copy()
    for column in starts[:, :full].T:
        draws += windows[column]
    with np.errstate(invalid="ignore", divide="ignore"):
        rates = total[..., [1, 2, 4]] / total[..., [0, 0, 3]]
        boot = draws[..., [1, 2, 4]] / draws[..., [0, 0, 3]]
    rows = []
    for j, lag in enumerate(LAGS):
        for k, metric in enumerate(("hit", "use", "early")):
            for contrast in ("C", *CONTRASTS, "C-D", "C-F", "C-G"):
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


def check_intervals(directory, paths, flags):
    keys = ["lag", "metric", "contrast"]
    fields = ["estimate", "lo", "hi"]
    table = read_csv(directory, "intervals", keys + fields + ["empty"])
    numbers(table, ["lag", "empty"], "intervals")
    numbers(table, fields, "intervals", nullable=True)
    got = unique_index(table, keys, "intervals")
    expected = unique_index(intervals(paths, flags), keys, "expected intervals")
    compare_index(got.index, expected.index, "intervals")
    diff = max(compare_numeric(got[c], expected[c], CI_ATOL, "intervals." + c) for c in fields)
    compare_numeric(got["empty"], expected["empty"], 0, "intervals.empty")
    omitted = {f"{lag}/{metric}/{contrast}": int(count)
               for (lag, metric, contrast), count in expected["empty"].items() if count}
    return dict(rows=len(got), days=DAYS, replicates=REPS, max_abs_error=diff,
                empty_draws_by_contrast=omitted)


def verify(directory):
    calls = check_calls(directory)
    paths = check_paths(directory, calls)
    flags = check_wave_flags(directory, calls)
    return dict(ok=True, calls=len(calls), retained=int(calls.K.sum()),
                sends={model: len(sent_calls(calls, model)[0]) for model in METHODS},
                paths=len(paths), wave_flags=len(flags), unique_waves=WAVES,
                summary=check_summary(directory, paths, "summary"),
                recent=check_summary(directory, paths[paths.t >= RECENT], "recent"),
                month=check_summary(directory, paths, "month"),
                intervals=check_intervals(directory, paths, flags),
                **check_waves(directory, flags))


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
