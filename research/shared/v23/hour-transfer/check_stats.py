"""LC11 independent switch, coverage and paired block interval check.

python -B check_stats.py OUT WAVES_CSV_GZ NEW_REPORT_JSON
Uses only the direction lock, the separately verified quotes and historical wave file.
"""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd


MINUTE = 60_000
HOUR = 60 * MINUTE
DAY = 24 * HOUR
START = pd.Timestamp("2024-12-01", tz="UTC").value // 1_000_000
END = pd.Timestamp("2026-12-01", tz="UTC").value // 1_000_000
DAYS = (END - START) // DAY
REPS = 10_000
LAGS = (2, 5)
POOLS = ("J", "X", "H", "K")
REF = ("O", "R", "Q", "D", "E", "L")
ARMS = ("P", *REF, "V")
WAVE_SHA = "1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def inputs(directory, wave_path):
    lock = pd.read_csv(directory/"locked.csv")
    check(set(lock.pool) == set(POOLS), "unexpected clock groups")
    check(not lock.duplicated(["pool", "t"]).any(), "duplicate lock")
    check(lock[list(ARMS)].isin([-1, 1]).all().all(), "direction must be +/-1")
    check(((lock.t >= START) & (lock.t + 36*MINUTE <= END)).all()
          and (lock.t % (5*MINUTE) == 0).all(), "time outside five-minute grid")
    check((lock.hour == (lock.t // HOUR) * HOUR).all(), "hour mismatch")
    clocks = {k: v.set_index("t").sort_index() for k, v in lock.groupby("pool")}
    for pool, c in clocks.items():
        check((np.diff(c.index) >= HOUR).all(), "cooldown: "+pool)
    check(len(clocks["J"]) == 711 and len(clocks["X"]) == 716, "LC10 counts")
    check(not len(clocks["J"].index.intersection(clocks["X"].index)), "LC10 overlap")
    hourly = clocks["H"]
    check(np.array_equal(hourly.index, np.arange(START, END, HOUR)), "hourly coverage")
    for p, frame in clocks.items():
        if p in ("H", "K"):
            check((frame.index == frame.hour).all() and frame.O.equals(frame.V), "hourly baseline")
        features = [a for a in ARMS if a != "O"]
        check(np.array_equal(frame[features].to_numpy(), hourly.loc[frame.hour, features].to_numpy()),
              "hourly direction mapping: "+p)
    check(np.array_equal(hourly.P.to_numpy()[:-1], hourly.L.to_numpy()[1:]), "lagged predictions")

    q = pd.read_csv(directory/"quotes.csv", usecols=["t", "lag", "entry", "exit", "actual"])
    check(q.actual.isin([-1, 0, 1]).all() and set(q.lag) == set(LAGS), "quotes data")
    valid = q.entry.gt(0) & q.exit.gt(0)
    check(np.array_equal(q.actual, np.sign((q.exit-q.entry).where(valid, 0))), "outcome mismatch")
    outcomes = q.pivot(index="t", columns="lag", values="actual")
    check(np.array_equal(outcomes.index, np.unique(lock.t)) and not outcomes.isna().any().any(),
          "incomplete quote pairs")

    check(sha(wave_path) == WAVE_SHA, "wave archive mismatch")
    wave = pd.read_csv(wave_path, compression="gzip", usecols=["touch", "anchor", "side"])
    wave = wave[(wave.touch >= START) & (wave.touch < END)].sort_values("touch")
    check(len(wave) == 10314 and (np.diff(wave.touch) >= HOUR).all(), "wave count or spacing")
    check(wave.side.isin([-1, 1]).all() and (wave.anchor <= wave.touch).all(), "wave fields")
    return clocks, outcomes, wave


def wave_counts(clocks, wave):
    # Forward match from each receipt to the next touch at least five minutes away.
    # Both sequences have one-hour spacing, so matching is unique in either direction.
    touch = wave.touch.to_numpy()
    side = wave.side.to_numpy()
    anchor = wave.anchor.to_numpy()
    rows = []
    for pool, frame in clocks.items():
        for lag in LAGS:
            receipts = frame.index.to_numpy() + lag*MINUTE
            candidates = np.searchsorted(touch, receipts + 5*MINUTE)
            r = np.flatnonzero(candidates < len(touch))
            r = r[touch[candidates[r]] <= receipts[r] + 29*MINUTE]
            k = candidates[r]
            check(len(np.unique(k)) == len(k), "duplicate wave match")
            late = receipts[r] > anchor[k]
            for arm in ARMS:
                if pool in ("K", "H") and arm == "V":
                    continue
                wrong = frame[arm].to_numpy()[r] != side[k]
                # Codes 0, 1, 2, 3 = early, late, wrong, silent.
                codes = np.full(len(touch), 3, dtype=int)
                codes[k] = np.where(wrong, 2, late.astype(int))
                for s in (0, 1, -1):
                    part = codes[side == s] if s else codes
                    e, l, w, n = np.bincount(part, minlength=4)
                    rows.append(dict(pool=pool, arm=arm, lag=lag, side=s, waves=len(part),
                                     early=e, late=l, wrong=w, silent=n))
    return pd.DataFrame(rows)


def daily_counts(clocks, outcomes):
    # The denominator is independent of both arm and lag. A missed price stays in it.
    daily = np.zeros((DAYS, len(POOLS), len(LAGS), 2+len(REF)), dtype=np.int64)
    switches = []
    for i, pool in enumerate(POOLS):
        frame = clocks[pool]
        day = (frame.index.to_numpy()-START)//DAY
        for j, lag in enumerate(LAGS):
            truth = outcomes.loc[frame.index, lag].to_numpy()
            wins = frame.P.to_numpy() == truth
            stats = daily[:, i, j]
            np.add.at(stats[:, 0], day, 1)
            np.add.at(stats[:, 1], day, wins)
            for col, arm in enumerate(REF, 2):
                old = frame[arm].to_numpy() == truth
                np.add.at(stats[:, col], day, old)
                switches.append(dict(pool=pool, arm=arm, lag=lag, n=len(frame),
                                     flip=(frame.P != frame[arm]).sum(),
                                     fixed=(wins & ~old).sum(), spoiled=(old & ~wins).sum()))
    return daily, pd.DataFrame(switches)


def bootstrap(daily, starts):
    # Circular seven-day window totals. Last draw keeps only its first two days.
    window = np.zeros_like(daily)
    for offset in range(7):
        window += np.roll(daily, -offset, axis=0)
        if offset == 1:
            totals = window[starts[:, -1]].copy()
    for indexes in starts[:, :-1].T:
        totals += window[indexes]
    return totals


def intervals(daily):
    check(DAYS == 730, "calendar length")
    starts = np.random.default_rng(2411).integers(DAYS, size=(REPS, 105))
    totals = np.concatenate([daily.sum(axis=0, keepdims=True), bootstrap(daily, starts)], axis=0)
    with np.errstate(invalid="ignore"):
        rates = totals[..., 1:] / totals[..., :1]
    rows = []
    for i, pool in enumerate(POOLS):
        for j, lag in enumerate(LAGS):
            p = rates[:, i, j, 0]
            variants = {"P": p}
            for k, arm in enumerate(REF, 1):
                if arm != "E":  # E is a switch comparator only.
                    variants["P-"+arm] = p - rates[:, i, j, k]
            if pool == "K":
                variants["P-H"] = p - rates[:, POOLS.index("H"), j, 0]
            for name, values in variants.items():
                draws = values[1:]
                draws = draws[np.isfinite(draws)]
                lo, hi = np.quantile(draws, [.025, .975], method="linear") if len(draws) else (np.nan, np.nan)
                rows.append(dict(pool=pool, lag=lag, contrast=name, estimate=values[0],
                                 lo=lo, hi=hi, empty=REPS-len(draws)))
    return pd.DataFrame(rows)


def compare(got, expected, keys, label):
    check(set(got.columns) >= set(expected.columns), label+": absent fields")
    check(not got.duplicated(keys).any() and not got[keys].isna().any().any(), label+": invalid keys")
    a = got.set_index(keys).sort_index()
    b = expected.set_index(keys).sort_index()
    check(a.index.equals(b.index), label+": mismatched keys")
    err = 0.0
    for name in b.columns:
        x, y = a[name].to_numpy(float), b[name].to_numpy(float)
        tol = 1e-10 if name in ("estimate", "lo", "hi") else 0
        good = np.isclose(x, y, rtol=0, atol=tol, equal_nan=True)
        if not good.all():
            idx = np.flatnonzero(~good)[0]
            raise ValueError(f"{label} {a.index[idx]} {name}: got {x[idx]}, expected {y[idx]}")
        err = max(err, float(np.max(np.abs(x[np.isfinite(y)]-y[np.isfinite(y)]), initial=0)))
    return {"rows": len(b), "max_abs_error": err}


def verify(directory, wave_path):
    clocks, outcomes, wave = inputs(directory, wave_path)
    daily, switches = daily_counts(clocks, outcomes)
    report = dict(verified=True, paired_times=len(outcomes), wave_count=len(wave),
                  locked_sha256=sha(directory/"locked.csv"), quotes_sha256=sha(directory/"quotes.csv"),
                  pools={p: len(frame) for p, frame in clocks.items()}, days=DAYS, draws=REPS)
    for label, expected, keys in [
        ("switch", switches, ["pool", "arm", "lag"]),
        ("waves", wave_counts(clocks, wave), ["pool", "arm", "lag", "side"]),
        ("intervals", intervals(daily), ["pool", "lag", "contrast"]),
    ]:
        actual = pd.read_csv(directory/(label+".csv"), float_precision="round_trip")
        report[label] = compare(actual, expected, keys, label)
    return report


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: python -B check_stats.py OUT WAVES_CSV_GZ NEW_REPORT_JSON")
    result = verify(Path(sys.argv[1]), Path(sys.argv[2]))
    with Path(sys.argv[3]).open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write("\n")
