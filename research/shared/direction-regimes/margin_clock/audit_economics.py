"""Fresh integer barrier scan and Decimal cash flows from the frozen issue list. No scorer imports."""
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from decimal import Decimal
import gzip
import json
from math import isclose
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
M = 60000
ZERO = Decimal(0)
CONTROL = ("B", "fade", "trend", "buy", "sell", "net", "opposite")
TOTALS = ("n", "issued", "silent", "unpriced", "flat", "flagged", "right", "priced",
          "charged", "moved_before", "first", "wrong_first", "early_right")
MONEY = ("gross", "funding", "net7", "net15bp")


def methods(arm):
    return ("X", *CONTROL) + (("O",) if arm == "P" else ())


def rows(path):
    read = gzip.open if path.suffix == ".gz" else open
    with read(path, "rt", encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def expect(ok, label):
    if not ok:
        raise ValueError(label)


def groups(side):
    if side == 0:
        return ("all",)
    return ("all", "long" if side == 1 else "short")


def match(row, k, target):
    if target is None:
        expect(row[k] == "", ("should be missing", k, row[k]))
    else:
        expect(isclose(float(row[k]), float(target), rel_tol=1e-11, abs_tol=2e-9),
               (k, row[k], target))


def first(grid, clock):
    j = (clock-1701388800000)//M
    expect(0 <= j < len(grid["delay"]), "bounds")
    ms = int(grid["delay"][j])
    price = int(grid["price"][j])
    flag = int(grid["suspect"][j])
    return (0, 0, flag) if ms >= 10000 else (clock+ms, price, flag)


def cross(values, p):
    if p:
        for j, candle in enumerate(values):
            up = (int(candle[1])-p)*500 >= p
            down = (p-int(candle[2]))*500 >= p
            if up or down:
                return j, int(up)-int(down)
    return -1, 0


def reconstruct(r, p, g, dates, book):
    d = int(r["d"])
    wait = int(r["wait"])
    reference = d+wait*M
    entry_ms, x, problem = first(g, reference)
    end_ms, y, issue = first(g, reference+30*M)
    k = (d-1638316800000)//M
    window = p[k:k+wait+30]
    pre, _ = cross(window[:wait], int(p[k-1, 3]))
    j, hit = cross(window[wait:], x)
    good = bool(x and y)
    path = bool(x and len(window) == wait+30 and min(window[:, 4]) > 0)
    before = bisect_right(dates, entry_ms)
    after = bisect_right(dates, end_ms)
    event = 0
    cost = ZERO
    if good and after != before:
        expect(before+1 == after, "single funding event")
        event = dates[before]
        cost = book[event]
    actual = (int(y > x)-int(y < x)) if good else 0
    for key, value in dict(entry_ms=entry_ms, end_ms=end_ms, price=x, end=y, received=reference,
                           priced=int(good), suspect=problem | issue, event=event, pre=pre, at=j,
                           first_side=hit, path=int(path), actual=actual,
                           early=hit if path and pre == -1 and j >= 5 else 0).items():
        expect(value == int(r[key]), (d, wait, key, value, r[key]))
    match(r, "move", Decimal(10000*(y-x))/x if good else None)
    match(r, "fee", cost*10000/x if good else None)
    match(r, "turnover", Decimal(x+y)/x if good else None)
    return x, y, cost, actual


def reassess(row, method, outcome):
    x, y, expense, sign = outcome
    side = int(row[method])
    live = bool(x and y and side)
    correct = int(sign*side > 0)
    touched = int(row["first_side"])*side*int(row["path"])
    scores = Counter(n=1, issued=int(side != 0), silent=int(side == 0), unpriced=int(not x or not y),
                     flat=int(bool(x) and x == y), flagged=int(row["suspect"]), right=correct,
                     priced=int(live), charged=int(live and int(row["event"]) > 0),
                     moved_before=int(int(row["pre"]) >= 0), first=int(touched > 0),
                     wrong_first=int(touched < 0), early_right=int(correct and int(row["early"])*side > 0))
    if live:
        scores["gross"] = Decimal((y-x)*10000*side)/x
        scores["funding"] = expense*side*10000/x
        for bps, field in [(7, "net7"), (15, "net15bp")]:
            cash = (Decimal(y-x)-expense)*side
            bill = Decimal(bps*(x+y))/10000
            scores[field] = (cash-bill)*10000/x
    return scores


def cases(home, inputs):
    p = np.load(inputs/"perp.npy", allow_pickle=False, mmap_mode="r")
    with np.load(HERE.parent/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        g = dict(z)
    f = {int(r["event_ms"]): Decimal(r["rate"])*Decimal(r["mark"])*100
         for r in rows(HERE.parent/"onset_clock/settlements.csv")}
    times = sorted(f)
    expected = {}
    for r in rows(home/"locked/calls.csv"):
        for wait in ["2", "5"]:
            idx = r["age"], r["arm"], r["d"], wait
            expect(idx not in expected, "duplicate")
            expected[idx] = r
    counts = defaultdict(Counter)
    matched = defaultdict(Counter)
    stability = defaultdict(Counter)
    both = {}
    n = cost_checks = 0
    for r in rows(home/"observations/ledger.csv.gz"):
        a, arm, when, lag = r["age"], r["arm"], r["d"], r["wait"]
        expected_row = expected.pop((a, arm, when, lag))
        expect(all(r[k] == v for k, v in expected_row.items()), "changed forecast")
        outcome = reconstruct(r, p, g, times, f)
        n += 1
        for name in methods(arm):
            s = reassess(r, name, outcome)
            cost_checks += s["priced"]*2
            common = (r["window"], arm, a, lag)
            for group in groups(int(r[name])):
                for date in ("", r["month"]):
                    counts[(*common, name, group, date)].update(s)
                pair = (r["window"], arm, a, name, group)
                both.setdefault((*pair, when), {})[lag] = s["right"]
            if name == "X":
                x = s["right"]
            else:
                for group in groups(int(r["X"])):
                    tab = matched[(*common, name, group)]
                    tab["n"] += 1
                    tab["disagree"] += int(r["X"] != r[name])
                    tab[("neither", "damaged", "fixed", "both")[2*x+s["right"]]] += 1
                    tab["gain"] += x-s["right"]
    expect(not expected, "missing results")
    for key, pair in both.items():
        t = stability[key[:-1]]
        t[("neither", "only5", "only2", "both")[2*pair["2"]+pair["5"]]] += 1
        t["n"] += 1
    return counts, matched, stability, n, cost_checks


def summaries(home, totals, matched, joint):
    checked = 0
    for path in ("summary.csv", "monthly.csv.gz"):
        seen = set()
        for r in rows(home/"results"/path):
            key = (r["window"], r["arm"], r["age"], r["wait"], r["method"], r["side"], r.get("month", ""))
            expect(key not in seen, "duplicate group")
            seen.add(key)
            v = totals.get(key, Counter())
            for field in TOTALS:
                expect(v[field] == int(r[field]), (key, field, v[field], r[field]))
            for field in MONEY:
                match(r, field, v[field]/v["priced"] if v["priced"] else None)
            for col, num in [("rate", "right"), ("first_rate", "first"), ("early_rate", "early_right")]:
                match(r, col, v[num]/v["n"] if v["n"] else None)
        expect(len(seen) == (612 if path == "summary.csv" else 11016), "group count")
        checked += len(seen)
    for line in rows(home/"results/corrections.csv"):
        k = tuple(line[v] for v in ("window", "arm", "age", "wait", "reference", "by_X"))
        c = matched.pop(k, Counter())
        for col in ("n", "both", "disagree", "fixed", "damaged", "neither", "gain"):
            expect(int(line[col]) == c[col], ("corrections", k, col))
        checked += 1
    for line in rows(home/"results/stability.csv"):
        k = tuple(line[v] for v in ("window", "arm", "age", "method", "side"))
        c = joint.pop(k, Counter())
        for col in ("n", "both", "only2", "only5", "neither"):
            expect(int(line[col]) == c[col], ("delays", k, col))
        checked += 1
    expect(not matched and not joint and checked == 12474, "complete comparisons")
    return checked


def months():
    return [str(s)[:7] for s in np.arange("2023-12", "2026-12", dtype="datetime64[M]")]


def intervals(home, counts):
    draws = np.random.default_rng(29122611).integers(0, 30, size=(20000, 30))
    w = np.zeros_like(draws)
    for i, d in enumerate(draws):
        w[i] = np.bincount(d, minlength=30)
    evaluated = 0
    complete = 0
    status = {}
    for r in rows(home/"results/contrasts.csv"):
        key = tuple(r[v] for v in ("window", "arm", "age", "wait"))
        window, arm, age, lag = key
        names = methods(arm)
        wins = [counts[(*key, name, "all", "")]["right"] for name in names]
        size = counts[(*key, "X", "all", "")]["n"]
        top = max(wins[1:])
        tied = [m for m, v in zip(names[1:], wins[1:]) if v == top]
        expect((size, wins[0], top, tied[0], "|".join(tied)) ==
               (int(r["n"]), int(r["x"]), int(r["base"]), r["winner"], r["best_ties"]), "best")
        match(r, "delta", (wins[0]-top)/size if size else None)
        complete += 1
        if age != "5" or window != "primary":
            expect(r["lo"] == r["hi"] == "" and r["passes"] == "0", "auxiliary interval")
            continue
        dates = months()[:30]
        totals = w @ np.array([counts[(*key, "X", "all", date)]["n"] for date in dates])
        paths = {name: w @ np.array([counts[(*key, name, "all", date)]["right"] for date in dates])
                 for name in names}
        positive = totals > 0
        leader = np.maximum.reduce([paths[name] for name in names[1:]])
        differences = np.sort((paths["X"]-leader)[positive]/totals[positive])
        expect(len(differences)+int(r["empty"]) == 20000, "empty draws")
        for name, pct in [("lo", .00625), ("hi", .99375)]:
            location = pct*(len(differences)-1)
            i = int(location)
            value = differences[i]+(differences[min(i+1, len(differences)-1)]-differences[i])*(location-i)
            match(r, name, value)
            if name == "lo":
                passed = bool(value > 0 and positive.all())
                expect(int(r["passes"]) == int(passed), "decision threshold")
                status[arm, lag] = passed
        evaluated += 1
    expect((complete, evaluated) == (24, 4), "tests")
    official = json.loads((home/"results/decision.json").read_text())["primary"]
    for arm in ["P", "J"]:
        ok = {name: True for name in ("volume", "support", "accuracy", "gain")}
        for lag in ["2", "5"]:
            ok["gain"] &= status[arm, lag]
            for group in ("all", "long", "short"):
                c = counts[("primary", arm, "5", lag, "X", group, "")]
                ok["accuracy"] &= c["n"] > 0 and 10*c["right"] >= 7*c["n"]
                if group == "all":
                    ok["volume"] &= c["issued"] >= 600
                else:
                    ok["support"] &= c["n"] >= 100
        ok["passed"] = all(ok.values())
        expect(ok == official[arm], "verdict")
    return evaluated


def run(inputs, output):
    counts, matched, stability, n, fees = cases(HERE, inputs)
    tables = summaries(HERE, counts, matched, stability)
    tests = intervals(HERE, counts)
    report = dict(records=n, cost_calculations=fees, checked_summary_rows=tables, intervals=tests,
                  resamples=20000, errors=0)
    with output.open("x") as f:
        json.dump(report, f, sort_keys=True, indent=2)
        f.write("\n")
    print(report)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
