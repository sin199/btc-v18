"""Pointwise recomputation of each refresh, without the vectorized feature or forecasting code."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from math import log1p, fsum, exp
from pathlib import Path
import json
import sys

import numpy as np

from .audit_economics import (rows, expect, groups, reassess, match, reconstruct,
                              months, TOTALS, MONEY, HERE)

NAMES = ("X00", "X01", "X10", "X11", "F1", "B1")
MIN = 60000
ORIGIN = 1638316800000


def sign(x):
    return int(x > 0)-int(x < 0)


def btc(p, i):
    a = p[i-61:i]
    if len(a) != 61 or min(a[:, 4]) <= 0:
        return None, False
    result = []
    for k in [1, 5, 15, 60]:
        v = a[-k-1, 3]
        result.append((int(a[-1, 3])-int(v))*10000/int(v))
    for k in [5, 15]:
        part = a[-k:]
        result.append(2*int(part[:, 5].sum())/int(part[:, 4].sum())-1)
    for k in [11, 60]:
        top, bot = int(a[-k:, 1].max()), int(a[-k:, 2].min())
        result.append((int(a[-1, 3])-bot)/(top-bot) if top > bot else .5)
        if k == 11:
            narrow = (top-bot)*500 <= bot
    result.append((top-bot)*10000/bot)
    return result, narrow


def positions(a, i):
    s = a[i-60:i+1]
    if len(s) != 61 or s.min() < 0:
        return None

    def g(v):
        return sign(v)*log1p(abs(v)*1.e-8)
    def growth(n):
        left, right = s[n], s[-1]
        return int(right[0]-left[0])-int(right[1]-left[1])
    return [g(int(s[-1, 0]-s[-16, 0])), g(int(s[-1, 1]-s[-16, 1])),
            g(growth(-6)), g(growth(0)), g(growth(-16))]


def score(fit, x):
    scaled = [1.]
    for obs, mu, sd in zip(x, fit["mean"], fit["scale"], strict=True):
        scaled.append(max(-4., min(4., (obs-mu)/sd)))
    def predict(weights):
        linear = fsum(c*v for c, v in zip(scaled, weights, strict=True))
        return 1/(1+exp(-linear))
    return round(1.e8*(predict(fit["up"])-predict(fit["down"])))


def compute(p, m, d, lag, fit):
    a = (d-ORIGIN)//MIN
    k = a+lag-1
    original, ok = btc(p, a)
    expect(ok, "old quiet decision")
    current, narrow = btc(p, k)
    left = positions(m, a-5)
    right = positions(m, k-5)
    status = {"margin_d": int(left is not None), "margin_e": int(right is not None),
              "price_e": int(current is not None), "quiet_e": int(narrow)}
    scores = dict(B1=score(fit["B"], current) if current else 0)
    t = -sign(current[3]) if current else 0
    for tag, bars in enumerate((original, current)):
        for fresh, money in enumerate((left, right)):
            value = 0
            if bars and money:
                features = bars + money + [abs(money[-1])*bars[2]]
                value = score(fit["X"], features)
            scores[f"X{tag}{fresh}"] = value
    return scores, t, status


def check_inputs(home, p, m):
    fits = {int(f["block"]): f for f in json.loads((home/"locked/models.json").read_text())["fits"]
            if f["age"] == 5}
    expected = {}
    for row in rows(home/"locked/calls.csv"):
        if int(row["age"]) == 5:
            for w in (2, 5):
                expected[int(row["d"]), row["arm"], w] = row
    book = {}
    counts = defaultdict(Counter)
    errors = rounding = 0
    for r in rows(home/"updates.csv"):
        d, lag = int(r["d"]), int(r["wait"])
        key = d, r["arm"], lag
        old = expected.pop(key)
        expect(all(old[k] == r[k] for k in ("window", "month", "arm", "d", "b", "block")), "identity")
        b = int(r["block"])
        expect(b == max(k for k in fits if k <= d), "block from decision")
        s, fade, flags = compute(p, m, d, lag, fits[b])
        expect(int(r["b"]) == d-5*MIN and int(r["latest"]) == d+(lag-6)*MIN and
               int(r["update"]) == d+(lag-1)*MIN, "timestamps")
        expect(all(int(r[k]) == v for k, v in flags.items()), "missing updates")
        expect(int(r["F1"]) == fade and r["X00"] == old["X"], "baseline")
        for name, z in s.items():
            delta = z-int(r["score_"+name])
            expect(abs(delta) <= 1, (d, name, delta))
            rounding += int(delta != 0)
            errors += int(int(r[name]) != sign(z))
        book[key] = r
        counts[r["arm"], r["window"], r["wait"]].update(
            n=1, gaps_before=1-flags["margin_d"], gaps_after=1-flags["margin_e"],
            missing_bars=1-flags["price_e"], widened=flags["price_e"]-flags["quiet_e"])
    expect(not expected and not errors, "prediction audit")
    return book, counts, dict(updated=len(book), integer_scores=5*len(book), one_unit=rounding,
                              reference_differences=0, errors=0)


def confirm(inputs, source, output):
    p = np.load(inputs/"perp.npy", allow_pickle=False, mmap_mode="r")
    a = np.load(source/"positions.npy", allow_pickle=False, mmap_mode="r")
    _, _, result = check_inputs(HERE, p, a)
    with output.open("x") as f:
        json.dump(result, f, sort_keys=True, indent=2)
        f.write("\n")
    print(result)


def verify_totals(home, totals, status):
    checked = 0
    for r in rows(home/"arrival/summary.csv"):
        k = tuple(r[f] for f in ("arm", "window", "wait", "method", "side"))
        counts = totals.pop(k, Counter())
        for f in TOTALS:
            expect(counts[f] == int(r[f]), (k, f))
        for f in MONEY:
            match(r, f, counts[f]/counts["priced"] if counts["priced"] else None)
        for f, num in (("rate", "right"), ("first_rate", "first"), ("early_rate", "early_right")):
            match(r, f, counts[num]/counts["n"] if counts["n"] else None)
        checked += 1
    for r in rows(home/"arrival/status.csv"):
        values = status.pop((r["arm"], r["window"], r["wait"]))
        expect(all(int(r[k]) == v for k, v in values.items()), "status")
        checked += 1
    expect(checked == 152 and not status and not totals, "all method groups")
    return checked


def verify_changes(home, outcomes):
    rng = np.random.default_rng(29122612)
    counts = rng.integers(30, size=(20000, 30))
    weights = np.vstack([np.bincount(i, minlength=30) for i in counts])
    checked = intervals = positive = 0
    for r in rows(home/"arrival/changes.csv"):
        a, b = r["method"], r["reference"]
        key = r["arm"], r["window"], r["wait"]
        rows_in_group = outcomes[key]
        stats = Counter()
        monthly = Counter()
        denominator = Counter()
        for record, truth in rows_in_group:
            m = record["month"]
            one, two = int(record[a]), int(record[b])
            x, y = int(one*truth > 0), int(two*truth > 0)
            stats.update(method_right=x, reference_right=y, fixed=int(x > y), damaged=int(x < y),
                         changed=int(one != two), lost_voice=int(one == 0 and two != 0),
                         regained=int(one != 0 and two == 0), n=1, gain=x-y)
            monthly[m] += x-y
            denominator[m] += 1
        for field, value in stats.items():
            expect(value == int(r[field]), (key, a, b, field))
        match(r, "delta", stats["gain"]/stats["n"])
        if (a, b) == ("X11", "X10") and r["window"] == "primary":
            def sample(c):
                return weights @ np.array([c[k] for k in months()[:30]])
            den = sample(denominator)
            good = den > 0
            vals = sample(monthly)[good] / den[good]
            lo, hi = np.percentile(vals, [.625, 99.375])
            match(r, "lo", lo)
            match(r, "hi", hi)
            ok = int(lo > 0 and good.all())
            positive += ok
            expect(int(float(r["passes"])) == ok and int(float(r["empty"])) == int((~good).sum()),
                   "update comparison")
            intervals += 1
        else:
            expect(r["lo"] == "" and r["hi"] == "", "descriptive only")
        checked += 1
    result = json.loads((home/"arrival/decision.json").read_text())
    expect(checked == 48 and intervals == 4 and result["positive_lower"] == positive and
           result["consistent"] == (positive == 4), "arrival claims")
    return checked


def verify_events(home, cohorts):
    records = Counter()
    for key, items in cohorts.items():
        times = []
        rows_by_time = {}
        for r, _ in items:
            receipt = int(r["update"])+MIN
            times.append(receipt)
            rows_by_time[receipt] = r
        times.sort()
        for w in rows(home.parent/"premium/market/waves.csv.gz"):
            if w["window"] != key[1]:
                continue
            for edge in ["0", "59"]:
                t = int(w["touch"])+int(edge)*1000
                a, b = bisect_left(times, t-30*MIN), bisect_right(times, t-5*MIN)
                expect(0 <= b-a <= 1, "arrival coverage")
                for name in NAMES:
                    if a < b:
                        code = int(w["side"])*int(rows_by_time[times[a]][name])
                        status = {-1: "opposite", 0: "silent", 1: "aligned"}[code]
                    else:
                        status = "absent"
                    for group in ["all", "up" if int(w["side"]) == 1 else "down"]:
                        records[(*key, edge, name, group, status)] += 1
    count = 0
    for line in rows(home/"arrival/waves.csv"):
        k = tuple(line[q] for q in ("arm", "window", "wait", "edge", "method", "group"))
        n = 0
        for f in ("aligned", "opposite", "silent", "absent"):
            value = records.pop((*k, f), 0)
            expect(value == int(line[f]), ("lead", k, f))
            n += value
        expect(n == int(line["total"]) == int(line["aligned"])+int(line["missed"]), "event tally")
        count += 1
    expect(count == 288 and not records, "all wave rows")
    return count


def review(home, bars, m):
    book, flags, result = check_inputs(home, bars, m)
    with np.load(home.parent/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        market = dict(z)
    from decimal import Decimal
    fees = {int(r["event_ms"]): Decimal(r["mark"])*Decimal(r["rate"])*100
            for r in rows(home.parent/"onset_clock/settlements.csv")}
    times = sorted(fees)
    metrics, groups_seen = defaultdict(Counter), defaultdict(list)
    cost_n = 0
    for r in rows(home/"observations/ledger.csv.gz"):
        if int(r["age"]) != 5:
            continue
        stamp = int(r["d"]), r["arm"], int(r["wait"])
        u = book.pop(stamp)
        key = r["arm"], r["window"], r["wait"]
        x = reconstruct(r, bars, market, times, fees)
        record = {**r, **u}
        groups_seen[key].append((record, x[-1]))
        for name in NAMES:
            ledger = reassess(record, name, x)
            cost_n += ledger["priced"]*2
            for direction in groups(int(u[name])):
                metrics[(*key, name, direction)].update(ledger)
    expect(not book, "every update priced")
    result.update(summary=verify_totals(home, metrics, flags),
                  changes=verify_changes(home, groups_seen), intervals=4,
                  coverage=verify_events(home, groups_seen), decimal_costs=cost_n)
    return result


if __name__ == "__main__":
    mode, *args = sys.argv[1:]
    inputs, source, output = map(Path, args)
    if mode == "lock":
        confirm(inputs, source, output)
    elif mode == "full":
        report = review(HERE, np.load(inputs/"perp.npy", mmap_mode="r", allow_pickle=False),
                        np.load(source/"positions.npy", mmap_mode="r", allow_pickle=False))
        with output.open("x") as out:
            json.dump(report, out, sort_keys=True, indent=2)
            out.write("\n")
        print(report)
    else:
        raise ValueError("expected lock or full")
