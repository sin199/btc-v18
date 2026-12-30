"""Offline standard-library audit of published evidence. No network, numpy or model imports.

A second implementation counts decisions directly from the ledger. It does not by itself
authenticate exchange archives, re-fit the models, or reproduce random month draws.
"""
from collections import Counter, defaultdict
from decimal import Decimal
from fractions import Fraction
from math import fsum, isclose
from pathlib import Path
import csv
import gzip
import json
import sys

from .common import HERE, M, Q, ROOT, SPLITS, ensure, verify, write_json

LABELS = ("Flow Control Stale Prior WithOption FadeOption Base First Close WithP AgainstP WithQ "
          "AgainstQ Fade15 Fade60 Long Short Agree").split()
SIDE = dict(long=1, short=-1, all=0)


def table(file):
    with (gzip.open(file, "rt") if file.suffix == ".gz" else file.open()) as stream:
        return list(csv.DictReader(stream))


def compare(row, expected, keys):
    ensure(set(row) == set(expected) | set(keys), ("audit schema", set(row) ^ (set(expected) | set(keys))))
    for key, v in expected.items():
        if v is None:
            ok = row[key] == ""
        elif isinstance(v, float):
            ok = bool(row[key]) and isclose(float(row[key]), v, abs_tol=3e-10, rel_tol=1e-11)
        elif isinstance(v, str):
            ok = row[key] == v
        else:
            ok = row[key] == str(int(v))
        ensure(ok, ("audit mismatch", {k: row[k] for k in keys}, key, row[key], v))


def ratio(a, b):
    return a/b if b else None


def encode(row):
    decimals = {"turns", "move", "expense"}
    return {k: v if k in ("clock", "month", "window") else float(v) if k in decimals else int(v)
            for k, v in row.items()}


def ledger():
    saved = table(HERE/"results/paths.csv.gz")
    source = table(HERE/"lock/predictions.csv")
    forecast = {(v["clock"], int(v["d"])): v for v in source}
    roster = {(clock, d, lag) for (clock, d) in forecast for lag in [2, 5, 7, 10]}
    market = {(v["clock"], int(v["d"]), int(v["minutes"])): v for v in table(Q/"paths/prices.csv.gz")}
    precise = {(v["clock"], int(v["d"]), int(v["minutes"])): v for v in table(Q/"exact/times.csv.gz")}
    fees = {int(v["event_ms"]): Decimal(v["mark"])*Decimal(v["rate"])*100
            for v in table(ROOT/"onset_clock/settlements.csv")}
    groups = defaultdict(list)
    ensure(len(saved) == len(roster) == 3684 and len(source) == len(forecast), "panel size")
    for record in saved:
        r = encode(record)
        key = r["clock"], r["d"], r["minutes"]
        roster.remove(key)
        forecast_row = forecast[key[:2]]
        want = market[key]
        ensure(all(record[k] == forecast_row[k] for k in LABELS+["month", "window"]), "sign alignment")
        ensure(all(record[k] == want[k] for k in
                   "entry_ms entry end_ms end event actual received wave_start side_start anchor_start".split()),
               "market linkage")
        if key[2] < 7:
            y = precise[key]
            link = dict(side="side_exact", pre="before_exact", first_min="first_exact", ready="timely",
                        full_five="full5", valid="valid_wave", by="by_anchor")
            ensure(all(record[k] == y[z] for k, z in link.items()), "exact linkage")
        else:
            ensure(r["side"] == int(want["touch_side"]) and r["first_min"] == int(want["first"]) and
                   r["pre"] == int(want["before"]) and r["ready"] == int(want["eligible"]) and
                   r["valid"] == int(r["wave_start"] != 0) and r["full_five"] == int(r["first_min"] >= 5) and
                   r["by"] == int(r["valid"] and r["anchor_start"] >= r["received"]), "minute linkage")
        ensure(r["reversal"] == int(r["actual"]*r["side"] < 0), "reversal")
        for k in (1, 5, 15):
            z = r[f"mark_{k}"]
            ensure(z > 0 and r[f"flag_{k}"] == 0 and r[f"dir_{k}"] == (z > r["entry"])-(z < r["entry"]),
                   "early price")
        ensure(r["event"] == 0 or r["entry_ms"] < r["event"] <= r["end_ms"], "funding clock")
        opening, end = r["entry"], r["end"]
        for field, val in dict(move=(end-opening)*10_000/opening, turns=1+end/opening,
                               expense=float(fees.get(r["event"], 0)*10_000/opening)).items():
            ensure(isclose(val, r[field], abs_tol=1e-10), "ledger value")
        groups[(r["window"], r["clock"], r["minutes"])].append(r)
    ensure(len(groups) == 16 and not roster, "expected cells")
    return groups, forecast


def evaluate(batch, method, side):
    fresh = Counter()
    amounts = defaultdict(list)
    for r in batch:
        s = r[method]
        if not s or side and side != s:
            continue
        first, end = r["side"], r["actual"]
        fresh.update(sent=1, long_n=s == 1, short_n=s == -1, resolved=bool(first), no_touch=not first,
                     first_right=first == s, first_wrong=first == -s, before=r["pre"] >= 0,
                     too_fast=bool(first) and not r["full_five"], ready=r["ready"],
                     ready_right=bool(r["ready"] and first == s),
                     strict=bool(r["ready"] and first == s == end), reversals=first*end == -1,
                     won_then_reversed=first == s and end == -s, flat=end == 0, end_right=s == end,
                     funding_cross=r["event"] > 0)
        for k in (1, 5, 15):
            fresh[f"right_{k}"] += r[f"dir_{k}"] == s
        # PnL from cash flows, including both notionals and signed funding.
        gross = (r["end"]-r["entry"])*s*10_000/r["entry"]
        funding = r["expense"]*s
        amounts["gross_bp"].append(gross)
        amounts["funding_paid_bp"].append(funding)
        for bp in (7, 15):
            down = bp*(r["entry"]+r["end"])/r["entry"]
            amounts[f"net{bp}_bp"].append(gross-down-funding)
    counts = ("sent long_n short_n resolved no_touch unknown first_right first_wrong before too_fast "
              "ready ready_right strict reversals won_then_reversed flat end_right funding_cross "
              "right_1 right_5 right_15 missing_1 missing_5 missing_15").split()
    out = {k: fresh[k] for k in counts}
    n = fresh["sent"]
    out.update(roster=len(batch), first_rate=ratio(fresh["first_right"], fresh["resolved"]),
               first_per_sent=ratio(fresh["first_right"], n), first_per_roster=ratio(fresh["first_right"], len(batch)),
               end_rate=ratio(fresh["end_right"], n), ready_rate=ratio(fresh["ready_right"], fresh["ready"]))
    for k in (1, 5, 15):
        out[f"rate_{k}"] = ratio(fresh[f"right_{k}"], n)
    for name in ("gross_bp", "funding_paid_bp", "net7_bp", "net15_bp"):
        out[name] = ratio(fsum(amounts[name]), n)
    return out


def events():
    waves = defaultdict(dict)
    for w in table(ROOT/"premium/market/waves.csv.gz"):
        key, ts = w["window"], int(w["touch"])
        if key not in SPLITS:
            continue
        lo, hi = SPLITS[key]
        if lo <= ts < hi:
            ensure(ts not in waves[key], "wave duplicate")
            waves[key][ts] = int(w["side"])
    return waves


def missed(catalog, block, name, side):
    first = block[0]
    start, stop = SPLITS[first["window"]]
    lag = first["minutes"]
    expected = {t: s for t, s in catalog.items() if not side or s == side}
    near = at_end = 0
    for t in expected:
        near += t-start < (31+lag)*M
        at_end += stop-t <= (36-lag)*M
    seen = {}
    for t in block:
        key = t["wave_start"]
        if t["valid"] and t[name] and key in expected:
            ensure(t["side_start"] == expected[key] and key not in seen, "event alignment")
            seen[key] = (t[name] == expected[key], t["by"])
    n = len(expected)
    right = sum(r[0] for r in seen.values())
    return dict(waves=n, right=right, opposite=len(seen)-right, silent=n-len(seen), missed=n-right,
                recall=ratio(right, n), seen_by_anchor=sum(r[1] for r in seen.values()),
                correct_by_anchor=sum(r[1] for r in seen.values() if r[0]), start_edge=near, end_edge=at_end)


def contrast(batch, control, outcome, subset):
    label = "side" if outcome == "first" else "actual"
    pairs = Counter()
    different = 0
    for rec in batch:
        if subset == "Agree" and rec["Agree"] == 0 or label == "side" and not rec["side"]:
            continue
        f, b, a = rec["Flow"], rec[control], rec[label]
        pairs[f == a != 0, b == a != 0] += 1
        different += f != b
    fixed, harmed = pairs[1, 0], pairs[0, 1]
    shared = pairs[1, 1]
    n = sum(pairs.values())
    return dict(n=n, different=different, corrected=fixed, broken=harmed, both_right=shared,
                both_wrong=pairs[0, 0], new_ok=shared+fixed, old_ok=shared+harmed,
                change=fixed-harmed, delta=ratio(fixed-harmed, n))


def dual(a, b, method):
    slow = {r["d"]: r for r in b}
    stats = Counter()
    for fast in a:
        q = slow[fast["d"]]
        s = fast[method]
        if not s:
            continue
        x, y = fast["side"], q["side"]
        f = fast["actual"] == q["actual"] == s
        ready = bool(x == y == s and fast["ready"] and q["ready"])
        stats.update(sent=1, common=bool(x*y), opposite=x*y == -1, neither_touched=x == y == 0,
                     fast_only=x == s != y, slow_only=y == s != x, both_correct=x == y == s,
                     both_ready_right=ready, both_end_right=f, both_strict=f and ready)
    out = {k: stats[k] for k in ("sent common opposite neither_touched fast_only slow_only both_correct "
                                  "both_ready_right both_end_right both_strict").split()}
    out["common_rate"] = ratio(stats["both_correct"], stats["common"])
    out["both_per_sent"] = ratio(stats["both_correct"], stats["sent"])
    return out


def dynamic(a, b, base):
    slow = {r["d"]: r["side"] for r in b}
    scores = {0: 0}
    u = v = flexible = conflicts = fixed2 = fixed5 = 0
    for fast in a:
        x, y = fast["side"], slow[fast["d"]]
        u += bool(x)
        v += bool(y)
        choices = (-1, 1) if base == "free" else (fast["Flow"], fast[base])
        flexible += -1 in choices and 1 in choices
        gain = {(int(s == x != 0), int(s == y != 0)) for s in choices}
        if gain == {(1, 0), (0, 1)}:
            conflicts += 1
        else:
            fixed2 += max(w[0] for w in gain)
            fixed5 += max(w[1] for w in gain)
        after = {}
        for first, last in scores.items():
            for p, q in gain:
                after[first+p] = max(after.get(first+p, -1), last+q)
        scores = after
    goal2, goal5 = -(-7*u//10), -(-7*v//10)
    r = max(min(Fraction(i, u), Fraction(j, v)) for i, j in scores.items())
    gap = min(max(0, goal2-i)+max(0, goal5-j) for i, j in scores.items())
    return dict(flexible=flexible, conflicts=conflicts, n2=u, n5=v, fixed2=fixed2, fixed5=fixed5,
                need2=goal2, need5=goal5, min_missing=gap, possible_70=r >= Fraction(7, 10),
                upper_num=r.numerator, upper_den=r.denominator, upper_rate=float(r))


def skill(data, predictions, side):
    """Integer forecast units, including tied ranks. No rank library."""
    slow = {r["d"]: r["side"] for r in data[1]}
    sample = [(r["side"] == slow[r["d"]] == side, predictions[r["clock"], r["d"]]) for r in data[0]]
    y = sum(item[0] for item in sample)
    n = len(sample)
    answers = dict(n=n, positives=y, realized=y/n)
    for method in ("Control", "Flow"):
        label = ("up_" if side > 0 else "down_")+method
        values = [(actual, int(p[label])) for actual, p in sample]
        sse = sum((10**8*actual-z)**2 for actual, z in values)
        greater = sum((i > j)*2+(i == j) for a, i in values if a for b, j in values if not b)
        answers[method+"_mean"] = sum(z for _, z in values)/(n*10**8)
        answers[method+"_auc"] = ratio(greater, 2*y*(n-y))
        answers[method+"_brier"] = sse/(n*10**16)
    answers["delta"] = answers["Flow_brier"]-answers["Control_brier"]
    return answers


def rowset(path, keys):
    records = table(path)
    to_key = lambda r: tuple(r[k] for k in keys)
    group = {to_key(r): r for r in records}
    ensure(len(records) == len(group), "duplicate aggregate")
    return group


def verify_skills(groups, forecasts):
    key = ["window", "clock", "head"]
    by_month = key+["month"]
    all_rows = rowset(HERE/"information/heads.csv", key)
    month_rows = rowset(HERE/"information/month.csv", by_month)
    checks = len(all_rows)+len(month_rows)
    for window in SPLITS:
        for clock in ("P", "Q"):
            data = [groups[window, clock, lag] for lag in (2, 5)]
            for name, sign in (("up", 1), ("down", -1)):
                spec = (window, clock, name)
                aggregate = skill(data, forecasts, sign)
                months = sorted({a["month"] for a in data[0]})
                better = 0
                for month in months:
                    z = skill([[a for a in v if a["month"] == month] for v in data], forecasts, sign)
                    better += z["delta"] < 0
                    piece = dict(n=z["n"], positives=z["positives"], control=z["Control_brier"],
                                 flow=z["Flow_brier"], delta=z["delta"])
                    compare(month_rows.pop(spec+(month,)), piece, by_month)
                aggregate.update(improved=better, months=len(months))
                compare(all_rows.pop(spec), aggregate, key)
    ensure(not all_rows and not month_rows, "skill coverage")
    return checks


def validate(groups):
    keys = dict(summary="window clock minutes method side", monthly="window clock minutes month method side",
                waves="window clock minutes method side", paired="window clock minutes subset measure control",
                both="window clock method", bounds="window clock options", exclusions="window clock minutes target removed")
    keys = {k: v.split() for k, v in keys.items()}
    checks = {k: rowset(HERE/f"results/{k}.csv", v) for k, v in keys.items()}
    sizes = {k: len(v) for k, v in checks.items()}
    catalog = events()
    def assess(report, key, expected):
        compare(checks[report].pop(key), expected, keys[report])
    for (window, clock, lag), block in groups.items():
        stem = window, clock, str(lag)
        month_parts = defaultdict(list)
        for entry in block:
            month_parts[entry["month"]].append(entry)
        ensure(len(month_parts) == (12 if window == "primary" else 6), "calendar span")
        for method in LABELS:
            for name, s in SIDE.items():
                assess("summary", stem+(method, name), evaluate(block, method, s))
                assess("waves", stem+(method, name), missed(catalog[window], block, method, s))
                if method in ("Agree", "Base", "Control", "Flow"):
                    for m, records in month_parts.items():
                        assess("monthly", stem+(m, method, name), evaluate(records, method, s))
            if method not in ("Agree", "Flow"):
                for subset in ("Agree", "all"):
                    for measure in ("first", "end"):
                        assess("paired", stem+(subset, measure, method), contrast(block, method, measure, subset))
            if lag == 2:
                assess("both", (window, clock, method), dual(block, groups[window, clock, 5], method))
        if lag == 2:
            for base in ("Control", "Base", "free"):
                assess("bounds", (window, clock, base), dynamic(block, groups[window, clock, 5], base))
        if window == "primary" and clock == "P" and lag in (2, 5):
            for month in month_parts:
                retained = [r for r in block if r["month"] != month and r["side"]]
                hits = {k: sum(x[k] == x["side"] for x in retained) for k in LABELS if k not in ("Agree", "Flow")}
                new = sum(x["Flow"] == x["side"] for x in retained)
                hits["best"] = max(hits.values())
                for alt in ("Control", "Base", "best"):
                    assess("exclusions", stem+(alt, month), dict(n=len(retained), new_ok=new,
                           old_ok=hits[alt], delta=(new-hits[alt])/len(retained)))
    ensure(all(not v for v in checks.values()), "unexpected extra rows")
    return sizes


def verify_decision(groups):
    bands = table(HERE/"results/intervals.csv")
    decision = json.loads((HERE/"results/gates.json").read_text())
    enough = []
    for window in ("primary", "recent"):
        stage = []
        for lag in [2, 5]:
            batch = groups[window, "P", lag]
            stats = {}
            for name, side in SIDE.items():
                a = [r for r in batch if r["side"] and (side == 0 or r["Flow"] == side)]
                stats[name] = len(a), sum(r["Flow"] == r["side"] for r in a)
            expected = dict(twenty_per_month=sum(bool(r["Flow"]) for r in batch) >= (240 if window == "primary" else 120),
                            fifty_each_resolved=min(stats["long"][0], stats["short"][0]) >= 50)
            for name, (n, correct) in stats.items():
                expected[name+"_accuracy"] = n > 0 and Fraction(correct, n) >= Fraction(7, 10)
            if window == "primary":
                band = next(x for x in bands if x["target"] == "best" and int(x["minutes"]) == lag)
                expected["lower_above_zero"] = float(band["low"]) > 0
            else:
                best = max(sum(k[method] == k["side"] != 0 for k in batch)
                           for method in LABELS if method not in ("Agree", "Flow"))
                expected["positive_over_best"] = stats["all"][1] > best
            ensure(expected == decision[window]["checks"][str(lag)], "threshold")
            stage.extend(expected.values())
        ensure(all(stage) == decision[window]["pass_all"], "stage")
        enough.extend(stage)
    ensure(decision["candidate"] == all(enough), "verdict")
    return decision["candidate"]


def run(output):
    verify("ORIGIN", "CAPTURE", "SOURCE", "MODEL", "BOUND", "BINANCE", "SCORING", "ASC", "DATA",
           "LOCK", "RESULT", "INFO", "READER", "AUDIT_CODE")
    groups, forecasts = ledger()
    audits = validate(groups)
    report = dict(aggregates=audits, skills=verify_skills(groups, forecasts),
                  predictions=len(forecasts), paths=sum(map(len, groups.values())),
                  candidate=verify_decision(groups), errors=0)
    if output:
        write_json(output, report)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    run(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
