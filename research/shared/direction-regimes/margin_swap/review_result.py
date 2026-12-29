"""Recount all wave IDs, percentile intervals and the preregistered decision without the scorer."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np

from .recheck import (CALENDAR, CONTROLS, DELAYS, HOME, M, METHODS, ROOT, WINDOWS,
                      calendars, check, data, exact, month, pairs, rows, score, verify)


def waves(groups, out):
    market = {w: {} for w in WINDOWS}
    for r in rows(ROOT/"premium/market/waves.csv.gz"):
        if r["window"] in market:
            signals = market[r["window"]]
            t = int(r["touch"])
            verify(t not in signals, "wave deduplication")
            signals[t] = int(r["side"])
    counts, transfer, monthly = defaultdict(Counter), Counter(), defaultdict(Counter)
    for w in WINDOWS:
        times = sorted(market[w])
        verify(all(b-a >= M*60 for a, b in zip(times, times[1:])), "adjacent waves")
        for lag in DELAYS:
            for edge in (0, 59):
                for method in METHODS:
                    flags = {}
                    for d, sign, _ in groups[w, method].values():
                        lo = d+(lag+5)*M-1000*edge
                        hi = d+(lag+30)*M-1000*edge
                        for t in times[bisect_left(times, lo):bisect_right(times, hi)]:
                            verify(t not in flags, "two alerts cover the same wave")
                            flags[t] = sign*market[w][t]
                    if method == "Wait":
                        old = flags
                    if method == "Swap":
                        new = flags
                    for t in times:
                        val = flags.get(t, 0)
                        for tag in ("all", "up" if market[w][t] > 0 else "down"):
                            counts[w, lag, edge, method, tag][val] += 1
                        if method in ("Wait", "Swap"):
                            monthly[w, lag, edge, method, month(t)][val] += 1
                for t in times:
                    for tag in ("all", "up" if market[w][t] > 0 else "down"):
                        transfer[w, lag, edge, tag, old.get(t, 0), new.get(t, 0)] += 1
    found = set()
    for r in rows(out/"coverage.csv"):
        key = (r["window"], int(r["wait"]), int(r["edge"]), r["rule"], r["group"])
        v = counts[key]
        total = len(market[key[0]]) if key[-1] == "all" else sum(
            sign == (1 if key[-1] == "up" else -1) for sign in market[key[0]].values())
        verify(key not in found and sum(v.values()) == total, ("wave totals", key))
        found.add(key)
        check(r, aligned=v[1], opposite=v[-1], absent=v[0], missed=v[-1]+v[0], total=sum(v.values()))
    verify(len(found) == 240 and set(counts) == found, "all wave cells")
    baseline = 0
    for r in rows(ROOT/"margin_clock/paired/waves.csv"):
        if r["rule"] in ("XX", "1X", "2X") and r["arm"] == "P":
            name = {"XX": "XX", "1X": "First", "2X": "Wait"}[r["rule"]]
            v = counts[r["window"], int(r["wait"]), int(r["edge"]), name, r["group"]]
            check(r, aligned=v[1], opposite=v[-1], missed=v[-1]+v[0])
            baseline += 1
    verify(baseline == 72, "earlier wave results")
    transfers = set()
    for r in rows(out/"wave_changes.csv"):
        key = (r["window"], int(r["wait"]), int(r["edge"]), r["group"], int(r["old"]), int(r["new"]))
        verify(key not in transfers, "repeated change")
        transfers.add(key)
        check(r, waves=transfer[key])
    verify(len(transfers) == 216 and set(transfer) <= transfers, "wave transfer count")
    per_month = set()
    for r in rows(out/"wave_months.csv"):
        key = (r["window"], int(r["wait"]), int(r["edge"]), r["rule"], r["month"])
        v = monthly[key]
        check(r, total=sum(v.values()), aligned=v[1])
        per_month.add(key)
    verify(len(per_month) == 288 and per_month == set(monthly), "wave months")
    return monthly, dict(waves=sum(map(len, market.values())), coverage_rows=len(counts),
                         original_coverage=baseline, transitions=len(transfers), wave_months=len(per_month))


def band(values):
    y = sorted(values)
    def point(frac):
        rank = frac*(len(y)-1)
        i = int(rank)
        return y[i]+(rank-i)*(y[i+1]-y[i])
    return point(1/160), point(159/160)


def uncertainty(tally, ledger, out):
    months = CALENDAR[:30]
    draw = np.random.default_rng(29122614).integers(30, size=(20000, 30))
    freq = np.stack([np.bincount(sample, minlength=30) for sample in draw])
    # Use month multiplicities instead of expanding each sampled portfolio.
    freq = np.vstack([np.ones(30, dtype=np.int64), freq])
    targets = {}
    for lag in (2, 5):
        def count(model, what):
            return freq @ [tally["primary", lag, model, "all", m][what] for m in months]
        def caught(model):
            return freq @ [ledger["primary", lag, 0, model, m][1] for m in months]
        def by_model(model):
            sizes = count(model, "n")
            verify(sizes.min() > 0, "unexpected empty resample")
            return count(model, "right")/sizes
        methods = np.array([by_model(k) for k in CONTROLS])
        result = by_model("Swap")-methods.max(axis=0)
        winner = CONTROLS[int(methods[:, 0].argmax())]
        targets[lag, "accuracy"] = (winner, result)
        all_waves = freq @ [sum(ledger["primary", lag, 0, "Swap", m].values()) for m in months]
        verify(all_waves.min() > 0, "unexpected zero denominator")
        targets[lag, "extra_per_10000"] = ("Wait", (caught("Swap")-caught("Wait"))*10000/all_waves)
    passes = []
    for row in rows(out/"intervals.csv"):
        leader, distribution = targets.pop((int(row["wait"]), row["metric"]))
        low, high = band(distribution[1:])
        passes.append(bool(low > 0))
        check(row, against=leader, lo=low, hi=high, delta=distribution[0], empty=0)
    verify(not targets, "missing contrasts")
    values = [tally["primary", lag, "Swap", s, ""] for lag in DELAYS for s in ("all", "long", "short")]
    verdict = dict(accuracy=all(10*r["right"] >= 7*r["n"] for r in values), incremental=all(passes),
                   support=min(z["issued"] for z in values) >= 100,
                   volume=min(values[i]["issued"] for i in (0, 3)) >= 600)
    verdict["passed"] = all(verdict.values())
    verify(verdict == json.loads((out/"decision.json").read_text()), "decision")
    return dict(intervals=len(passes), resamples=len(draw), passed=verdict["passed"])


def run(out):
    for stem in ("CLOCK", "LOCK", "INPUTS", "RESULTS", "BARRIERS", "CHECK"):
        for line in (HOME/(stem+".sha256")).read_text().splitlines():
            digest, name = line.split(maxsplit=1)
            verify(sha256((HOME/name).read_bytes()).hexdigest() == digest, name)
    groups, slots = calendars()
    labels = data()
    support = {(t, lag) for choices in groups.values() for t, _, _ in choices.values() for lag in DELAYS}
    verify(support <= set(labels), "missing observations")
    tally, detail, result = score(groups, labels, out)
    result.update(pairs(detail, slots, out))
    result.update(limits=exact(slots, labels, out), price_paths=len(labels))
    monthly, counts = waves(groups, out)
    result.update(counts)
    result.update(uncertainty(tally, monthly, out))
    return result


if __name__ == "__main__":
    output = run(Path(sys.argv[1]))
    with Path(sys.argv[2]).open("x") as f:
        json.dump(output, f, indent=2, sort_keys=True)
        f.write("\n")
