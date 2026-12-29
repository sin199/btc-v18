"""Verify one-pass admission, then recover marks, costs, wave misses and monthly contrasts independently."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from decimal import Decimal
import json
from pathlib import Path
import sys

import numpy as np

from .audit_economics import (HERE, rows, expect, match, TOTALS, MONEY, groups,
                              months, reconstruct, reassess)


def sequence(home):
    grouped = defaultdict(list)
    for line in rows(home/"locked/calls.csv"):
        if line["age"] == "5":
            grouped[line["window"], line["arm"]].append(line)
    planned = {(r["window"], r["arm"], r["d"]): r for r in rows(home/"pairs.csv")}
    memo = defaultdict(dict)
    counts = Counter()
    for (w, a), lst in grouped.items():
        lst.sort(key=lambda x: int(x["d"]))
        for j in range(0, len(lst), 2):
            pick = {}
            for label in ("X", "B"):
                v = abs(int(lst[j]["score_"+label]))
                ref = sorted(abs(int(x["score_"+label])) for x in lst[max(0, j-40):j])
                pick[label] = j if v > (ref[len(ref)//2] if ref else 0) else j+1
            for k in range(j, min(j+2, len(lst))):
                x = lst[k]
                key = w, a, x["d"]
                saved = planned.pop(key)
                expect(all(saved[c] == x[c] for c in saved.keys() & x.keys()), "locked data")
                expect(int(saved["pair"]) == j//2+1 and int(saved["first"]) == int(k == j)
                       and int(saved["second"]) == int(k == j+1), "ordinary order")
                expect(int(saved["history"]) == min(k, 40), "history")
                for label in ("X", "B"):
                    expect(int(saved["keep_"+label]) == int(k == pick[label]), "upper median")
                    s = [abs(int(e["score_"+label])) for e in lst[max(0, k-40):k]]
                    expect(len(s)-bisect_left(sorted(s), abs(int(x["score_"+label]))) ==
                           int(saved["ge_"+label]), "ordinal rank")
                issued = {"1X" if k == j else "2X": "X"}
                if k == pick["X"]:
                    issued.update(XX="X", XB="B", XF="fade")
                    if a == "P":
                        issued["XO"] = "O"
                if k == pick["B"]:
                    issued.update(BB="B", BX="X")
                memo[key] = (x, "first" if k == j else "second", issued)
                counts["reviewed"] += 1
                counts["odd_choices"] += int(k == j)
                counts["final_unpaired"] += int(j+1 == len(lst))
    expect(not planned and len(memo) == counts["reviewed"], "pair schedule completeness")
    expect(sum(1 for _ in rows(home/"pairs.csv")) == len(memo), "duplicate decision")
    return memo, dict(counts)


def score(home, inputs, scheduled):
    p = np.load(inputs/"perp.npy", mmap_mode="r", allow_pickle=False)
    with np.load(HERE.parent/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        book = dict(z)
    charges = {int(x["event_ms"]): Decimal(x["mark"])*Decimal(x["rate"])*100
               for x in rows(HERE.parent/"onset_clock/settlements.csv")}
    dates = sorted(charges)
    totals = defaultdict(Counter)
    seen = set()
    for x in rows(home/"observations/ledger.csv.gz"):
        if x["age"] != "5":
            continue
        w, a, d, lag = x["window"], x["arm"], x["d"], x["wait"]
        expect((w, a, d, lag) not in seen, "price pair")
        seen.add((w, a, d, lag))
        original, seat, rules = scheduled[w, a, d]
        expect(all(original[k] == x[k] for k in original), "same decision")
        prices = reconstruct(x, p, book, dates, charges)
        for test, expr in rules.items():
            base = reassess(original | x, expr, prices)
            for side in groups(int(original[expr])):
                for part in ("", x["month"], seat):
                    totals[w, a, lag, test, side, part].update(base)
    expect(len(seen) == 2*len(scheduled), "ledger alignment")
    return totals


def inspect(home, totals):
    counted = 0
    for file, exp in (("summary.csv", 180), ("seats.csv", 360), ("monthly.csv.gz", 3240)):
        seen = set()
        for r in rows(home/"paired"/file):
            key = tuple(r[k] for k in ("window", "arm", "wait", "rule", "side"))+(r.get("seat", r.get("month", "")),)
            expect(key not in seen, "duplicate result")
            seen.add(key)
            v = totals[key]
            for field in TOTALS:
                expect(int(r[field]) == v[field], ("total", key, field))
            for field in MONEY:
                match(r, field, v[field]/v["priced"] if v["priced"] else None)
            for dst, src in [("rate", "right"), ("early_rate", "early_right"), ("first_rate", "first")]:
                match(r, dst, v[src]/v["n"] if v["n"] else None)
        expect(len(seen) == exp, ("tally", file, len(seen)))
        counted += len(seen)
    return counted


def coverage(home, roster, market):
    waves = defaultdict(list)
    for r in rows(market):
        waves[r["window"], "up" if r["side"] == "1" else "down"].append(int(r["touch"]))
    for z in waves.values():
        z.sort()
    mapping = defaultdict(list)
    for (w, a, tm), (x, seat, rules) in roster.items():
        for test, expr in rules.items():
            mapping[w, a, test].append((int(tm), int(x[expr])))
    seen = set()
    for r in rows(home/"paired/waves.csv"):
        key = tuple(r[k] for k in ("window", "arm", "rule", "wait", "edge", "group"))
        expect(key not in seen, "duplicate wave group")
        seen.add(key)
        w, a, test, lag, edge, group = key
        c = Counter()
        for side, direction in (("up", 1), ("down", -1)):
            if group not in (side, "all"):
                continue
            listing = waves[w, side]
            c["total"] += len(listing)
            prev = 0
            for d, choice in mapping[w, a, test]:
                expect(prev+3600000 <= d, "nonoverlap")
                prev = d
                start = d+(int(lag)+5)*60000-int(edge)*1000
                n = bisect_right(listing, start+1500000)-bisect_left(listing, start)
                c[{0: "silent", 1: "aligned", -1: "opposite"}[choice*direction]] += n
        c["absent"] = c["total"]-c["silent"]-c["aligned"]-c["opposite"]
        c["missed"] = c["total"]-c["aligned"]
        expect(all(int(r[k]) == v for k, v in c.items()), ("misses", key))
    expect(len(seen) == 360, "all wave tables")
    return len(seen)


def compares(home, t):
    idx = np.random.default_rng(29122613).integers(30, size=(20000, 30))
    mult = np.array([np.bincount(j, minlength=30) for j in idx])
    checks = 0
    decision = {}
    for r in rows(home/"paired/contrasts.csv"):
        w, a, lag = r["window"], r["arm"], r["wait"]
        labels = "XX BB 1X 2X BX XB XF".split()+["XO"]*(a == "P")
        values = [t[w, a, lag, key, "all", ""] for key in labels]
        rank = [Decimal(c["right"])/c["n"] for c in values]
        high = max(rank[1:])
        j = rank.index(high, 1)
        expect(r["best"] == "|".join(k for k, v in zip(labels[1:], rank[1:]) if v == high), "winner")
        for field, c in [("", values[0]), ("best_", values[j])]:
            for part in ("n", "right"):
                expect(int(r[field+part]) == c[part], "budget")
        match(r, "delta", rank[0]-high)
        if w != "primary":
            expect(r["lo"] == r["hi"] == "" and int(r["passes"]) == 0, "recent is descriptive")
            continue
        counts, hits = [mult @ np.asarray([[t[w, a, lag, k, "all", d][col] for k in labels]
                                           for d in months()[:30]]) for col in ["n", "right"]]
        valid = (counts > 0).all(axis=1)
        expect(int(r["empty"]) == int((~valid).sum()), "resamples")
        rates = hits[valid]/counts[valid]
        diff = np.sort(rates[:, 0]-rates[:, 1:].max(1))
        for field, q in (("lo", .00625), ("hi", .99375)):
            point = (len(diff)-1)*q
            i = int(point)
            val = diff[i]+(point-i)*(diff[min(i+1, len(diff)-1)]-diff[i])
            match(r, field, val)
            if field == "lo":
                expect((val > 0 and valid.all()) == bool(int(r["passes"])), "lower endpoint")
        checks += 1
        decisions = decision.setdefault(a, {})
        status = [t[w, a, lag, "XX", k, ""] for k in ("all", "long", "short")]
        flags = dict(volume=status[0]["issued"] >= 600, support=min(v["n"] for v in status[1:]) >= 100,
                     accuracy=all(v["n"] > 0 and v["right"]*10 >= v["n"]*7 for v in status),
                     gain=bool(int(r["passes"])))
        for key, value in flags.items():
            decisions[key] = decisions.get(key, True) and value
    expect(checks == 4 and decision == json.loads((home/"paired/diagnostic.json").read_text()), "diagnostic")
    return checks


if __name__ == "__main__":
    mode, source, target = sys.argv[1:]
    roster, facts = sequence(HERE)
    if mode == "full":
        totals = score(HERE, Path(source), roster)
        facts.update(summary_rows=inspect(HERE, totals), tests=compares(HERE, totals),
                     wave_groups=coverage(HERE, roster, HERE.parent/"premium/market/waves.csv.gz"))
    elif mode != "lock":
        raise ValueError("expected lock or full")
    with Path(target).open("x") as f:
        f.write(json.dumps(facts, indent=2, sort_keys=True)+"\n")
    print(facts)
