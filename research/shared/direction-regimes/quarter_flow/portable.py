"""Check key numbers and mathematical limits using Python 3.11+ only. No network or raw caches."""
from bisect import bisect_right
from collections import Counter
from decimal import Decimal
from hashlib import file_digest
from pathlib import Path
from math import isclose
import csv
import gzip
import json
import sys

HERE = Path(__file__).resolve().parent
SIDES = {"long": 1, "short": -1}
METRICS = {"first": (0, 1), "end": (2, 3), "joint": (0, 1, 2, 3)}
MONTHS = {"primary": 30, "recent": 6}


def verify(expression, label):
    if not expression:
        raise ValueError(label)


def pins(folder=HERE):
    files = set()
    for manifest in sorted(folder.glob("*.sha256")):
        verify(manifest.is_file() and not manifest.is_symlink(), manifest)
        for line in manifest.read_text(encoding="utf-8").splitlines():
            expected, key = line.split("  ", 1)
            path = (folder/key).resolve(strict=True)
            verify(path.is_relative_to(folder.parent) and not Path(key).is_absolute(), key)
            with path.open("rb") as f:
                verify(file_digest(f, "sha256").hexdigest() == expected, key)
            files.add(key)
    for required in ["PLAN.md", "lock/calls.csv", "results/gate.json", "exact/times.csv.gz",
                     "limits/proof.json", "versions/calls.csv", "../onset_clock/settlements.csv"]:
        verify(required in files, ("missing receipt", required))
    return len(files)


def rows(key):
    open_file = gzip.open if key.endswith(".gz") else open
    with open_file(HERE/key, "rt", encoding="utf-8", newline="") as source:
        yield from csv.DictReader(source)


def keymap(table, fields):
    data = {}
    for row in table:
        key = tuple(row[field] for field in fields)
        verify(key not in data, ("duplicate", key))
        data[key] = row
    return data


def witness(values, ids, record):
    # In this dataset a single rate bound is tight in every subproblem.
    # For each metric, zeros are free but successes can buy at most floor(10*h/7)
    # observations in its denominator. Test a simultaneous witness against this
    # elementary bound, without trusting the optimizer or floating point duals.
    bins = Counter(values)
    types = sorted(bins)
    verify(record["outcomes"] == [list(t) for t in types] and
           record["available"] == [bins[t] for t in types], "population")
    selected = []
    for group, n in zip(types, record["kept"], strict=True):
        verify(type(n) is int and 0 <= n <= bins[group], "invalid counts")
        selected.extend([group]*n)
    bounds = []
    for i in ids:
        n = sum(row[i] != 0 for row in selected)
        hit = sum(row[i] == 1 for row in selected)
        verify(n and hit*10 >= n*7, "insufficient rate or empty")
        maximum = 10*sum(row[i] == 1 for row in values)//7 + sum(row[i] == 0 for row in values)
        bounds.append(maximum)
    verify(len(selected) == min(bounds), ("ceiling", len(selected), bounds))
    proof = record["certificate"]
    weights = proof["weights"]
    verify(len(weights) == 2*len(ids) and all(type(w) is int and w >= 0 for w in weights)
           and type(proof["unit"]) is int and proof["unit"] > 0, "invalid weights")
    upper = -sum(weights[len(ids):])
    for t, qty in bins.items():
        rates = [{-1: -7, 0: 0, 1: 3}[t[i]] for i in ids] + [int(t[i] != 0) for i in ids]
        upper += qty*max(0, proof["unit"]+sum(w*j for w, j in zip(weights, rates, strict=True)))
    verify(upper//proof["unit"] == len(selected), "dual check")
    result = Counter(total=len(values), ceiling=len(selected))
    for i, k in enumerate(("first2", "first5", "end2", "end5")):
        result[k+"_n"] = sum(row[i] != 0 for row in selected)
        result[k+"_ok"] = sum(row[i] == 1 for row in selected)
    return result


def bounds(group):
    keys = ["window", "rule", "metric"]
    proofs = keymap(json.loads((HERE/"limits/proof.json").read_text()), keys+["side"])
    sides = keymap(rows("limits/sides.csv"), keys+["side"])
    total = keymap(rows("limits/ceiling.csv"), keys)
    out = {}
    for tag, months in MONTHS.items():
        for rule in ("First", "Base"):
            for metric, ids in METRICS.items():
                k = (tag, rule, metric)
                joint = Counter()
                for side, value in SIDES.items():
                    name = k+(side,)
                    values = [tuple(value*x for x in scores) for rec, scores in group[tag] if int(rec[rule]) == value]
                    result = witness(values, ids, proofs.pop(name))
                    claim = sides.pop(name)
                    verify(all(int(claim[key]) == v for key, v in result.items()), ("side", name))
                    joint.update(result)
                summary = total.pop(k)
                verify(all(int(summary[key]) == v for key, v in joint.items()) and
                       int(summary["target"]) == months*20 and int(summary["months"]) == months and
                       int(summary["below"]) == months*20-joint["ceiling"] and
                       isclose(float(summary["ceiling_per_month"]), joint["ceiling"]/months), ("total", k))
                out["/".join(k)] = joint["ceiling"]
    verify(not (sides or proofs or total), "unexpected bounds")
    return out


def check():
    q = {r["d"]: r for r in rows("lock/calls.csv") if r["clock"] == "Q"}
    prices = keymap((r for r in rows("exact/times.csv.gz") if r["clock"] == "Q"), ["d", "minutes"])
    verify(len(q) == 888 and len(prices) == len(q)*2, "price slots")
    costs = {int(x["event_ms"]): Decimal(x["rate"])*Decimal(x["mark"])*100
             for x in rows("../onset_clock/settlements.csv")}
    times = sorted(costs)
    lag = keymap((x for x in rows("lag/inputs.csv.gz")), ["d", "lag_input"])
    ex = keymap(rows("exact/summary.csv"), ["window", "clock", "minutes", "side"])
    tab = keymap(rows("results/summary.csv"), ["window", "clock", "minutes", "rule", "side"])
    comp = keymap(rows("lag/score.csv"), ["window", "minutes", "lag_input", "group", "side"])
    groups = {w: [] for w in MONTHS}
    out = {}
    for w in MONTHS:
        sample = [r for r in q.values() if r["window"] == w]
        for r in sample:
            fast, slow = [prices[r["d"], m] for m in ["2", "5"]]
            actual = tuple(int(x["side_exact"]) for x in (fast, slow)) + tuple(int(x["actual"]) for x in (fast, slow))
            verify(all(a in (-1, 0, 1) for a in actual) and all(a for a in actual[2:]), "coded sides")
            groups[w].append((r, actual))
        for m in ["2", "5"]:
            tally = Counter()
            for r in sample:
                d = r["d"]
                x = prices[d, m]
                start, stop = int(x["entry_ms"]), int(x["end_ms"])
                planned = int(d)+int(m)*60000
                verify(0 <= start-planned < 10000 and 0 <= stop-planned-1800000 < 10000, "reference price")
                side, actual, first = int(r["First"]), int(x["actual"]), int(x["side_exact"])
                a, b = int(x["entry"]), int(x["end"])
                verify(side in (-1, 1) and str(side) == x["First"] and (b-a)*actual > 0 and min(a, b) > 0, "direction")
                f = sum((costs[t] for t in times[bisect_right(times, start):bisect_right(times, stop)]), Decimal(0))
                hit = int(side == first)
                correct = int(side == actual)
                early = int(x["first_exact"]) > 5 or (x["first_exact"] == "5" and
                                                        int(x["first_ms"])-start >= 300000)
                strict = int(bool(hit and correct and early and x["before_exact"] == "-1"))
                wave = int(x["wave_ms"]) or int(x["wave_start"])
                seen = int(300000 <= wave-start <= 1800000)
                covered = int(seen and side == int(x["side_start"]))
                verify((hit, strict, covered) == tuple(int(x[k]) for k in
                       ("first_right", "strict_exact", "covered")), ("derived fields", d))
                tally.update(n=1, end_ok=correct, reference=int(int(r["Base"]) == actual),
                             first_right=hit, enrolled=int(first != 0), strict_exact=strict,
                             covered=covered, opposite=seen-covered, no_hit=int(first == 0))
                for fee in [7, 15]:
                    tally["net"+str(fee)] += ((b-a-f)*10000*side-fee*(a+b))/a
                for shift in ["1", "5"]:
                    if lag[d, shift]["status"] == "same":
                        tally["same"+shift] += 1
                        tally["end"+shift] += correct
            raw = tab[w, "Q", m, "First", "all"]
            only = tab[w, "Q", m, "Base", "all"]
            detail = ex[w, "Q", m, "all"]
            verify(tally["end_ok"] == int(raw["end_ok"]) and tally["reference"] == int(only["end_ok"]),
                   "reference direction")
            for key in ("n", "first_right", "enrolled", "covered", "opposite", "strict_exact", "no_hit"):
                verify(tally[key] == int(detail[key]), ("exact summary", key))
            for key in ("net7", "net15"):
                n = tally[key]/len(sample)
                verify(abs(Decimal(raw[key])-n) < Decimal("1e-10"), ("costs", key))
                tally[key] = str(round(n, 5))
            for shift in ("1", "5"):
                r = comp[w, m, shift, "confirmed", "all"]
                verify(tally["same"+shift] == int(r["n"]) and tally["end"+shift] == int(r["end_ok"]), "lag")
            out[w+"/"+m] = dict(tally)
    gate = json.loads((HERE/"results/gate.json").read_text())
    verify(not gate["passed"] and len(gate["failed"]) == 16 and
           {k for k, v in gate["tests"].items() if v} == {"frequency", "both_sides"}, "decision")
    return dict(scores=out, limits=bounds(groups), passed=gate["passed"], errors=0)


if __name__ == "__main__":
    n_files = pins()
    result = json.dumps(check(), sort_keys=True, indent=2, allow_nan=False)+"\n"
    if len(sys.argv) == 2:
        with Path(sys.argv[1]).open("x") as f:
            f.write(result)
    elif len(sys.argv) == 1:
        archived = HERE/"audit/portable.json"
        verify(archived.read_text() == result, "stored independent check")
        print(f"Checked {n_files} unique files, 888 paired alerts and all 24 side bounds")
        print(result, end="")
    else:
        raise SystemExit("Usage: python -S -m quarter_flow.portable [NEW_JSON]")
