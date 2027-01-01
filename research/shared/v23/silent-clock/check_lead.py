"""Independent LC08 opportunity audit. Run with Python 3.11+ and check_paths.py.

python -B check_lead.py BARS ARC OUT_DIR REACH_CSV REALIZED_CSV REPORT_JSON

Use the pinned wave labels and locked candidate scores. Rebuild all sends and
flags. Visit each five-minute grid point once and test actual receipt clocks
against its next touch. No scan of a wave-specific feasible T interval and no
greedy selection of nonoverlapping signals are needed.
"""
from bisect import bisect_right
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

import pandas as pd

import check_paths as replay
from check_paths import MIN, START, END, require

CALLS = "35c2afe884c10f26e2f05442237082582dcd78c1dfb0e49af6a2a52890b49c43"
FLAGS = "db59ba834d2353b9d7acb7b21c5d99ef20ecff86cd3fe477c82c8644afd8bf1e"
REACH = "group side waves grid raw passed right right60 second first joint joint60".split()
REALIZED = "group side model waves right second first joint".split()


def hidden_waves(calls, selected, waves, flags_csv):
    records = []
    for model, sent in selected.items():
        for lag in (2, 5):
            _, details = replay.recall(model, sent, lag, calls, waves)
            records.extend(details)
    flags = pd.DataFrame(records, columns=replay.FLAG_FIELDS)
    replay.compare(flags, flags_csv, ["model", "lag", "touch"])
    hidden = flags[(flags.model == "A") & (flags.lag == 5) & (flags.reason == "hidden")]
    require(len(hidden) == 491 and hidden.status.eq("silent").all(), "hidden A5")
    return set(hidden.touch)


def probe(calls, market):
    # A valid entry can still be timed if the terminal quote is missing.
    result = {}
    invalid = 0
    for r in calls.itertuples(index=False):
        k = (r.t - replay.CUTS[0]) // MIN
        close = int(market[0][k - 1, 3])
        actual = []
        both = True
        for lag in (2, 5):
            path = replay.simulate(market, r.t, r.a, close, r.H, r.L, lag)
            receipt = r.t + lag*MIN + path["entry_ms"] if path["entry"] else None
            invalid += int(receipt is None)
            actual.append(receipt)
            both = both and bool(path["use"])
        result[r.t] = (r, actual, both)
    require(len(result) == 42390, "raw candidate count")
    return result, invalid


def on_time(receipt, touch, anchor):
    return (receipt is not None and receipt <= anchor
            and 5*MIN <= touch - receipt <= 29*MIN)


def pair(receipts, touch, anchor):
    fast, slow = receipts
    return on_time(fast, touch, anchor) and on_time(slow, touch, anchor)


def boundaries():
    touch = 60*MIN
    low, high = touch - 29*MIN, touch - 5*MIN
    require(pair((low, low+3*MIN), touch, low+3*MIN), "inclusive early and anchor")
    require(not pair((low-1, low+3*MIN-1), touch, high), "fast too early")
    require(pair((high-3*MIN, high), touch, high), "inclusive late")
    require(not pair((high-3*MIN+1, high+1), touch, high+MIN), "slow too late")
    require(not pair((low+1, low+3*MIN+1), touch, low+3*MIN), "past anchor")
    require(not pair((None, high), touch, high) and
            not pair((low, None), touch, high), "missing entry")
    require(optimum([0, 5*MIN, 60*MIN, 115*MIN, 120*MIN]) == 3, "cooldown boundary")


def enumerate_times(waves, candidates):
    # Each bucket stores only successes, by touch, detector and signal time.
    touches = waves.touch.tolist()
    require(all(b-a >= 60*MIN for a, b in zip(touches, touches[1:])), "wave spacing")
    labels = dict(zip(touches, zip(waves.anchor, waves.side)))
    buckets = {touch: defaultdict(list) for touch in touches}
    for t in range(START, END-36*MIN+1, 5*MIN):
        i = bisect_right(touches, t)
        if i == len(touches):
            break
        touch = touches[i]
        anchor, side = labels[touch]
        record = buckets[touch]
        nominal = (t+2*MIN, t+5*MIN)
        eligible = pair(nominal, touch, anchor)
        if eligible:
            record["grid"].append(t)
        if t not in candidates:
            continue
        r, actual, both = candidates[t]
        if eligible:
            record["raw"].append(t)
            if r.old:
                record["passed"].append(t)
        if r.a != side:
            continue
        if r.old:
            for key, receipt in zip(("fast", "slow"), nominal):
                if on_time(receipt, touch, anchor):
                    record[key].append(t)
        if not eligible:
            continue
        second = pair([v+1000 for v in nominal], touch, anchor)
        first = pair(actual, touch, anchor)
        # C is evaluated on its own locked send indicator, independently of old.
        for prefix, enabled in (("", r.old), ("A", r.A), ("E", r.E), ("C", r.C)):
            if enabled:
                record[prefix+"right"].append(t)
                if second:
                    record[prefix+"second"].append(t)
                if first:
                    record[prefix+"first"].append(t)
                    if both:
                        record[prefix+"joint"].append(t)
    for flags in buckets.values():
        grid = flags.get("grid", [])
        require(not grid or grid[-1]-grid[0] < 60*MIN, "double-countable wave")
        same = set(flags.get("fast", [])) & set(flags.get("slow", []))
        require(same == set(flags.get("right", [])), "same-signal intersection")
    return buckets


def optimum(times):
    # dp[i] counts the best schedule using the first i sorted times. Skipping
    # time t preserves dp[i], taking t adds one to the last compatible prefix.
    times = sorted(times)
    dp = [0]
    for i, t in enumerate(times):
        j = bisect_right(times, t-60*MIN, 0, i)
        dp.append(max(dp[i], 1+dp[j]))
    return dp[-1]


def tables(waves, hidden, buckets):
    reach, realized = [], []
    labels = list(zip(waves.touch, waves.side))
    for name in ("all", "hidden"):
        for side in (0, 1, -1):
            subset = [buckets[t] for t, s in labels
                      if (name == "all" or t in hidden) and (not side or s == side)]
            counts = Counter(key for row in subset for key in row)
            base = dict(group=name, side=side, waves=len(subset))
            opportunity = dict(base)
            for field in ("grid", "raw", "passed", "right", "second", "first", "joint"):
                opportunity[field] = counts[field]
            for field in ("right", "joint"):
                times = [t for row in subset for t in row.get(field, [])]
                opportunity[field+"60"] = optimum(times)
            reach.append(opportunity)
            for model in "AEC":
                observed = dict(base, model=model)
                for field in ("right", "second", "first", "joint"):
                    observed[field] = counts[model+field]
                realized.append(observed)
    return pd.DataFrame(reach)[REACH], pd.DataFrame(realized)[REALIZED]


def main(bars, arc, out_dir, reach_csv, realized_csv, report_json):
    boundaries()
    calls_csv, flags_csv = out_dir / "calls.csv", out_dir / "wave_flags.csv"
    require(replay.digest(calls_csv) == CALLS, "locked calls")
    require(replay.digest(flags_csv) == FLAGS, "locked wave flags")
    market, waves = replay.read_market(bars, arc)
    calls, selected = replay.select(calls_csv, market[0])
    hidden = hidden_waves(calls, selected, waves, flags_csv)
    candidates, invalid = probe(calls, market)
    buckets = enumerate_times(waves, candidates)
    reach, realized = tables(waves, hidden, buckets)
    replay.compare(reach, reach_csv, ["group", "side"])
    replay.compare(realized, realized_csv, ["group", "side", "model"])
    split = sum("fast" in r and "slow" in r and "right" not in r for r in buckets.values())
    report = dict(verified=True, calls_sha256=CALLS, wave_flags_sha256=FLAGS,
                  history_sha256=replay.FINGERPRINTS[replay.HISTORY],
                  reach_sha256=replay.digest(reach_csv), realized_sha256=replay.digest(realized_csv),
                  reach_rows=len(reach), realized_rows=len(realized), test_waves=len(waves),
                  hidden_waves=len(hidden), raw_candidates=len(candidates), paths=2*len(candidates),
                  invalid_entries=invalid, separate_lag_false_positives_old_right=split,
                  cooldown_method="prefix dynamic programming", cooldown_checks=2*len(reach))
    with report_json.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, sort_keys=True, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
