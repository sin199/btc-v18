"""Independent pulse accounting with integer timestamps, decimal fees and full wave reconstruction."""
from bisect import bisect_left, bisect_right
from collections import defaultdict, Counter
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np

from ..audit_results import read, expect, near

P = Path(__file__).resolve().parent
ROOT = P.parent.parent
BASE, CUT, END, M = 1701388800000, 1780272000000, 1796083200000, 60000
ORIGIN = 1638316800000
DATES = dict(primary=(BASE, CUT), recent=(CUT, END))
RULES = "Lead B X USD Reverse Long Short Fade FxLead LocalLead RawLead".split()
LAGS = (2, 5, 7, 10)


def market():
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        price, delay, count, flags = [z[k].astype(np.int64) for k in ("price", "delay", "count", "suspect")]
    times = np.where(count > 0, BASE+np.arange(len(count))*M+delay, 0)
    raw = np.column_stack((times, price, count, flags))
    days = read(ROOT/"index_gap/rank-days.csv")
    expect(len(days)*1440 == len(price) == (END-BASE)//M, "every UTC day")
    for i, r in enumerate(days):
        shard = raw[i*1440:i*1440+1440]
        expect(sha256(shard[:, :3].astype("<i8").tobytes()).hexdigest() == r["verified"] and
               int(shard[:, 2].sum()) == int(r["records"]), r["date"])
    fresh = read(P/"verify/days.csv")
    subset = {}
    for c in read(P/"lock/signals.csv"):
        subset.setdefault(c["month"], int(c["d"]))
    expect(len(subset) == len(fresh) == 36, "sample months")
    for r in fresh:
        d = int(r["d"])
        j = (d-BASE)//M+2
        t = days[j//1440]
        expect(d == subset[r["month"]] and r["day"] == t["date"] and r["archive"] == t["sha256"]
               and r["minutes"] == t["verified"] and int(r["first_ms"]) == times[j] and
               int(r["cents"]) == price[j] and r["records"] == t["records"], "monthly print")
    return raw


def wave_data(p):
    truth = {}
    raw = read(ROOT/"premium/market/waves.csv.gz")
    for w, (a, b) in DATES.items():
        eligible = []
        # Enumerate anchors on their fixed grid, then order by the first crossing.
        for k in range((a-ORIGIN)//M, (b-ORIGIN)//M-30, 5):
            start, end = int(p[k, 0]), int(p[k+30, 0])
            if 500*abs(end-start) < start or min(p[k:k+31, 4]) <= 0:
                continue
            for n in range(30):
                above = (int(p[k+n, 1])-start)*500 >= start
                below = (start-int(p[k+n, 2]))*500 >= start
                if above or below:
                    sign = int(above)-int(below)
                    if n >= 5 and sign*(end-start) > 0:
                        eligible.append((ORIGIN+(k+n)*M, ORIGIN+k*M, sign))
                    break
        seen = []
        for event in sorted(eligible):
            if not seen or event[0] >= seen[-1][0]+60*M:
                seen.append(event)
        benchmark = [(int(r["touch"]), int(r["anchor"]), int(r["side"])) for r in raw if r["window"] == w]
        expect(benchmark == seen, ("wave history", w, len(seen), len(benchmark)))
        truth[w] = seen
    return truth


def audit_market(calls, bars):
    p = np.load(bars/"perp.npy", mmap_mode="r", allow_pickle=False)
    grid = market()
    test = p[(BASE-ORIGIN)//M:]
    mismatch = (test[:, 6] != grid[:, 2]) | ((test[:, 0] != grid[:, 1]) & (grid[:, 2] > 0))
    expect(np.array_equal(mismatch, grid[:, 3]), "flagged minutes")
    index = {int(x["event_ms"]): Decimal(x["rate"])*Decimal(x["mark"]) for x in read(ROOT/"onset_clock/settlements.csv")}
    events = sorted(index)
    ref = {(int(q["d"]), int(q["minutes"])): q for q in read(P/"results/ledger.csv.gz")}
    details = defaultdict(Counter)
    errors, prices, paid, count = 0, 0, 0, 0
    for d, row in calls.items():
        for lag in LAGS:
            old = ref[d, lag]
            expect(all(old[k] == v for k, v in row.items()), "published signals")
            j = (d-BASE)//M+lag
            a, x, _, s = map(int, grid[j])
            b, y, _, t = map(int, grid[j+30])
            expect(0 <= a-d-lag*M < 10000 and 0 <= b-d-(lag+30)*M < 10000 and x != y, "all four priced")
            truth = 1 if y > x else -1
            charges = events[bisect_right(events, a):bisect_right(events, b)]
            expect(len(charges) < 2, "cashflow")
            stamp = charges[0] if charges else 0
            checks = dict(entry=x, end=y, entry_ms=a, end_ms=b, received=d+lag*M, event=stamp,
                          actual=truth, e_flag=s, f_flag=t)
            expect(all(int(old[k]) == v for k, v in checks.items()), ("quotes", d, lag))
            amount = Decimal(1_000_000)*index.get(stamp, Decimal(0))/x
            movement = Decimal(10_000)*(y-x)/x
            turnover = Decimal(x+y)/x
            for k, v in dict(fee=amount, move=movement, turns=turnover).items():
                near(old[k], v, (d, k))
            errors += bool(s or t)
            prices += 2
            paid += len(charges)
            count += 1
            for k in RULES:
                sign = int(row[k])
                ok, base = (sign == truth), (int(row["X"]) == truth)
                fields = Counter(n=1, issued=int(sign != 0), correct=int(ok),
                                 fixed=int(ok and not base), spoiled=int(base and not ok),
                                 diff_X=int(sign != int(row["X"])), priced=int(sign != 0), flat=0,
                                 funded=int(sign != 0 and stamp > 0), suspect=int(bool(s or t)))
                if sign:
                    fields.update(gross=sign*movement, funding=sign*amount, net7=(movement-amount)*sign-7*turnover,
                                  net15=(movement-amount)*sign-15*turnover)
                for side in (["all", "long" if sign > 0 else "short"] if sign else ["all"]):
                    for month in ("", row["month"]):
                        details[row["window"], lag, k, side, month].update(fields)
    expect(count == len(ref), "ledger coverage")
    seen = set()
    for f in ["summary.csv", "months.csv.gz"]:
        for row in read(P/"results"/f):
            key = (row["window"], int(row["minutes"]), row["rule"], row["side"], row.get("month", ""))
            expect(key not in seen, "summary key")
            seen.add(key)
            data = details[key]
            expect(int(row["n"]) == data["n"], key)
            if not data["n"]:
                expect(not row["accuracy"], key)
                continue
            for k, v in data.items():
                near(row[k], v/data["priced"] if isinstance(v, Decimal) else v, (key, k))
            near(row["accuracy"], data["correct"]/data["n"], key)
            if data["issued"]:
                near(row["per_issued"], data["correct"]/data["issued"], key)
    expect(len(seen) == 38*4*11*3, "summary rows")
    return details, ref, wave_data(p), dict(verified_days=len(grid)//1440, raw_sample_days=36, prices=prices,
                                             funding_intervals=paid, flagged_pairs=errors, tables=len(seen))


def audit_waves(calls, data):
    tally = defaultdict(Counter)
    matches = set()
    for w, waves in data.items():
        totals = Counter(sign for _, _, sign in waves)
        times = [event[0] for event in waves]
        for m in LAGS:
            for sec in [0, 59]:
                for d, row in calls.items():
                    if w != row["window"]:
                        continue
                    r = d+m*M
                    i = bisect_left(times, r+5*M-sec*1000)
                    if i >= len(times) or times[i]+sec*1000 > r+30*M:
                        continue
                    touch, _, sign = waves[i]
                    matches.add((w, m, sec, d, touch, sign, (touch-r)//1000+sec))
                    for k in RULES:
                        for side in ("all", "up" if sign > 0 else "down"):
                            tally[w, m, sec, k, side][sign*int(row[k])] += 1
        for row in read(P/"results/waves.csv"):
            if row["window"] != w:
                continue
            k = (w, int(row["minutes"]), int(row["edge"]), row["rule"], row["group"])
            hist = tally[k]
            n = {"up": totals[1], "down": totals[-1], "all": len(times)}[k[-1]]
            for tag, value in dict(n=n, covered=hist[1], missed=n-hist[1], opposite=hist[-1],
                                   absent=n-hist[1]-hist[-1]).items():
                expect(int(row[tag]) == value, (k, tag))
            near(row["recall"], hist[1]/n, k)
    links = {(r["window"], *[int(r[k]) for k in ["minutes", "edge", "d", "touch", "direction", "lead_s"]])
             for r in read(P/"results/links.csv")}
    expect(links == matches, "link keys")
    return len(links)


def audit_pairs(calls, prices, totals):
    prior = read(P.parent/"lock/calls.csv")
    for r in read(P/"results/pairs.csv"):
        old = [int(z["d"]) for z in prior if z["window"] == r["window"] and z["Swap"] == "1"]
        s = Counter()
        for d, a in calls.items():
            if a["window"] != r["window"]:
                continue
            dmin = min(abs(t-d) for t in old)
            sign = a[r["rule"]]
            left, right = [prices[d, t]["actual"] == sign for t in [2, 5]]
            s.update(n=1, same_slot=dmin == 0, within_30min=dmin <= 30*M, distinct_from_X=sign != a["X"],
                     both=left and right, neither=not left and not right, early_only=left and not right,
                     late_only=not left and right)
        expect(all(int(r[k]) == v for k, v in s.items()), r["rule"])
    old = read(P.parent/"results/months.csv.gz")
    months = sorted({r["month"] for r in old if r["window"] == "primary"})
    ix = np.random.default_rng(30122602).choice(30, (20000, 30))
    for z in read(P/"results/intervals.csv"):
        lag, group = int(z["minutes"]), z["comparison"]
        def rates(k):
            if k == "original_X":
                vec = {r["month"]: r for r in old if r["rule"] == "X" and r["side"] == "all" and
                       int(r["minutes"]) == lag and r["calendar"] == "Swap"}
                y = np.array([int(vec[mo]["correct"]) for mo in months])
                n = np.array([int(vec[mo]["n"]) for mo in months])
            else:
                values = [totals["primary", lag, k, "all", mo] for mo in months]
                y = np.array([r["correct"] for r in values])
                n = np.array([r["n"] for r in values])
            return np.r_[y.sum()/n.sum(), y[ix].sum(1)/n[ix].sum(1)]
        reference = RULES[1:] if group == "best" else [group]
        base = np.max([rates(k) for k in reference], axis=0)
        diff = rates("Lead")-base
        lo, hi = np.percentile(diff[1:], [1.25, 98.75])
        for key, v in dict(diff=diff[0], low=lo, high=hi, baseline=base[0]).items():
            near(z[key], v, (group, key))
    gate = json.loads((P/"results/decision.json").read_text())
    for row in gate["checks"]:
        m = row["minutes"]
        for side in ["long", "short", "all"]:
            s = totals["primary", m, "Lead", side, ""]
            expect(s["correct"]*10 < 7*s["n"] and side+"_accuracy" in row["failures"], side)
        n = sum(totals["primary", m, "Lead", "all", mo]["n"] >= 20 for mo in months)
        expect(row["months_ge20"] == n and not gate["passed"], "cutoff")


def run(bars, dest):
    calls = {int(r["d"]): r for r in read(P/"lock/signals.csv")}
    totals, quotes, waves, facts = audit_market(calls, bars)
    facts.update(links=audit_waves(calls, waves), waves={w: len(g) for w, g in waves.items()})
    audit_pairs(calls, quotes, totals)
    facts.update(alerts=len(calls), lags=list(LAGS), rules=len(RULES), errors=0)
    with dest.open("x") as f:
        print(json.dumps(facts, indent=2, sort_keys=True), file=f)
    print(facts)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
