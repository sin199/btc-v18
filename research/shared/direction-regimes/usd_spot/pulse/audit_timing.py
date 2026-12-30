"""Independent earlier-control matching, direct minute inspection and month-block intervals."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import json
from math import log
from pathlib import Path
import sys
import numpy as np

from .audit_score import (P, ROOT, M, DATES, BASE, ORIGIN, read, market, wave_data, near, expect)


def match(p):
    issues = read(P/"lock/signals.csv")
    choices = {int(z["d"]) for z in read(P/"lock/screen.csv.gz") if z["reason"] in {"flat", "rank"}}
    pairs, forbidden = {}, set()
    meta = {}
    for z, claim in zip(issues, read(P/"matched.csv"), strict=True):
        d = int(z["d"])
        expect(d == int(claim["d"]) and z["window"] == claim["window"], "order")
        def factors(t):
            k = (t-ORIGIN)//M
            before = p[k-60:k]
            return int(max(before[:, 1]))/int(min(before[:, 2]))-1, sum(map(int, before[:, 6]))
        grid = {d-10080*w*M+offset*M for w in range(1, 5) for offset in range(-15, 16, 5)}
        candidates = {u for u in grid.intersection(choices) if u >= DATES[z["window"]][0]}
        a, b = factors(d)
        near(claim["range_bp"], 1e4*a, d)
        expect(int(claim["trades"]) == b, d)
        eligible, trial = 0, []
        for t in candidates:
            c, v = factors(t)
            if min(c, a, b, v) == 0 or max(a/c, c/a, b/v, v/b) > 2+1e-11:
                continue
            eligible += 1
            if t in forbidden:
                continue
            w = round((d-t)/(M*10080))
            offset = (t-d)//M+w*10080
            trial.append((abs(log(a)-log(c))+abs(log(b)-log(v)), abs(offset), -t, c, v, w, offset))
        expect([len(candidates), eligible, len(trial)] ==
               [int(claim[k]) for k in ("nearby", "caliper", "permitted")], ("pool", d))
        reason = "no_time" if not candidates else "caliper" if not eligible else "spacing" if not trial else "paired"
        expect(reason == claim["reason"], "missing")
        matched = int(claim["match"])
        if trial:
            gap, _, neg, c, v, w, offset = min(trial)
            expect(matched == -neg and (v, w, offset) == tuple(int(claim[k]) for k in
                   ["control_trades", "weeks", "dt"]), "neighbor")
            near(claim["distance"], gap, d)
            near(claim["control_bp"], c*10000, d)
            forbidden.update(range(matched-55*M, matched+60*M, 5*M))
            pairs[d] = matched
        else:
            expect(not matched, d)
        forbidden.update(range(d-55*M, d+60*M, 5*M))
        meta[d] = z
    return pairs, meta


def classify(p, grid, d, lag):
    start = (d-BASE)//M
    k = (d-ORIGIN)//M
    left = start+lag
    end = left+30
    price = int(grid[left, 1])
    last = int(grid[end, 1])
    before = int(p[k-1, 3])
    invalid = Counter()
    for j in range(start-1, end+1):
        values = p[k+j-start]
        at, q, count, suspect = map(int, grid[j])
        if not values[4]:
            invalid["empty"] += 1
        if suspect:
            invalid["flagged"] += 1
        if j in (left, end):
            if at-(BASE+j*M) >= 10000 or at == 0:
                invalid["late"] += 1
            if values[0] != q:
                invalid["open"] += 1
    if invalid:
        return ("unverified", -1, -1, 0, False), dict(invalid)
    def hit(first, n, base):
        for i in range(n):
            bar = p[first+i]
            up = int(bar[1])-base >= (base+499)//500
            dn = base-int(bar[2]) >= (base+499)//500
            if up or dn:
                return i, int(up)-int(dn)
        return -1, 0
    prior, _ = hit(k, lag, before)
    crossing, sign = hit(k+lag, 30, price)
    if prior != -1:
        return ("prior_hit", prior, crossing, sign, False), {}
    state = ("no_hit" if crossing == -1 else "two_sided" if sign == 0 else
             "fast_hit" if crossing < 5 else "late_one")
    return (state, prior, crossing, sign, state == "late_one" and sign*(last-price) > 0), {}


def audit(bars, dest):
    p = np.load(bars/"perp.npy", mmap_mode="r", allow_pickle=False)
    pairs, meta = match(p)
    old = {int(c["d"]): c for c in read(P.parent/"lock/calls.csv") if c["Swap"] == "1"}
    waves = wave_data(p)
    grid = market()
    schedule = {}
    for d, c in meta.items():
        schedule["Lead", d] = (int(c["Lead"]), d, c)
        if d in pairs:
            schedule["Control", d] = (0, pairs[d], c)
    for d, c in old.items():
        schedule["Original", d] = (int(c["X"]), d, c)
    group, results, errors, seen = defaultdict(Counter), {}, [], set()
    for r in read(P/"timing/paths.csv.gz"):
        arm, base, m = r["rule"], int(r["treated"]), int(r["minutes"])
        key = (arm, base, m)
        side, d, c = schedule[arm, base]
        w = c["window"]
        paired = arm != "Original" and base in pairs
        expect((side, d, w, c["month"], int(paired)) ==
               (int(r["side"]), int(r["d"]), r["window"], r["month"], int(r["paired"])), "date identity")
        expect(m in {2, 5} and key not in seen, "lag keys")
        seen.add(key)
        (state, prior, hit, sign, sustained), issue = classify(p, grid, d, m)
        if issue:
            errors.append(dict(d=d, arm=arm, minutes=m, reasons=issue))
        expect(state == r["state"] and (prior, hit, sign) ==
               tuple(int(r[k]) for k in ["before", "first", "polarity"]), key)
        receive = d+m*M
        links = waves[w]
        i = bisect_left(links, (receive+5*M, -1, -1))
        j = bisect_right(links, (receive+30*M, 10**14, 9))
        expect(j-i <= 1, "unambiguous")
        time, anchor, direction = links[i] if j > i else (0, 0, 0)
        info = dict(sustained=int(sustained), correct=int(sustained and side == sign), wave=j-i,
                    before_anchor=int(anchor >= receive), after_anchor=int(0 < anchor < receive),
                    aligned=int(side != 0 and side == direction))
        for name, val in dict(**info, touch=time, anchor=anchor, direction=direction, received=receive).items():
            expect(int(r[name]) == val, (key, name))
        labels = ["All"] if arm == "Lead" else [arm]
        if arm == "Lead" and paired:
            labels.append("Matched")
        for label in labels:
            counts = group[w, m, label]
            counts.update(info)
            counts["n"] += 1
            counts[state] += 1
        results[key] = info
    expect(len(seen) == len(schedule)*2, "all cases")
    for row in read(P/"timing/summary.csv"):
        stats = group[row["window"], int(row["minutes"]), row["group"]]
        for k in ("n", "unverified", "prior_hit", "fast_hit", "two_sided", "no_hit", "late_one",
                  "sustained", "correct", "wave", "before_anchor", "after_anchor", "aligned"):
            if row["group"] == "Control" and k in ("aligned", "correct"):
                expect(not row[k], "no control direction")
            else:
                expect(int(row[k]) == stats[k], k)
        for tag, k in (("crossed_rate", "wave"), ("sustained_rate", "sustained")):
            near(row[tag], stats[k]/stats["n"], tag)
    months = sorted({r["month"] for r in meta.values() if r["window"] == "primary"})
    counts = defaultdict(Counter)
    for d in pairs:
        if meta[d]["window"] != "primary":
            continue
        for m in (2, 5):
            for what in ("wave", "sustained"):
                a, b = [results[k, d, m][what] for k in ("Lead", "Control")]
                counts[m, what, meta[d]["month"]].update(n=1, issued=a, control=b, plus=a > b, minus=a < b)
    for r in read(P/"timing/months.csv"):
        v = counts[int(r["minutes"]), r["metric"], r["month"]]
        for k in ("n", "issued", "control", "plus", "minus"):
            expect(v[k] == int(r[k]), ("month", k))
    rng = np.random.default_rng(30122603)
    w = np.stack([np.bincount(ix, minlength=30) for ix in rng.choice(30, (20000, 30))])
    for r in read(P/"timing/paired.csv"):
        zs = [counts[int(r["minutes"]), r["metric"], k] for k in months]
        n = np.array([x["n"] for x in zs])
        diff = np.array([x["plus"]-x["minus"] for x in zs])
        for k in ("n", "issued", "control", "plus", "minus"):
            expect(sum(x[k] for x in zs) == int(r[k]), "paired total")
        a, b = np.percentile((w@diff)/(w@n), [2.5, 97.5])
        near(r["diff"], diff.sum()/n.sum(), "paired")
        near(r["low"], a, "interval")
        near(r["high"], b, "interval")
    report = dict(pairs=len(pairs), inspected_paths=len(seen), unverified=errors, errors=0)
    with dest.open("x") as f:
        print(json.dumps(report, indent=2, sort_keys=True), file=f)
    print(report)


if __name__ == "__main__":
    audit(*map(Path, sys.argv[1:]))
