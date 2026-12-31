"""Offline V23 check for two *complete*, paired, fixed-cohort arms. Never deploys."""
import argparse
import csv
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

from reference import recount

CASES = Path(__file__).resolve().parent / "cases"
# Independent anchor for the bundled historical oracle, even without Git.
LC03_REVIEW = "f81f2598c951e3122d7a70111af97edd9cfc5b337620dc991bad655c4209a52d"
MINUTE = 60_000
EMBARGO = 7 * 1440 * MINUTE
LOCK = ("t train_cut train_last baseline_train_last feature_end baseline_feature_end "
        "decision baseline_decision side baseline_side").split()
OBS = "t arm delay entry_at exit_at entry exit funding hit net14 net30".split()
DELAYS = (2, 5)
ARMS = {"A": "", "B": "baseline_"}
GROUPS = ("all", "long", "short")
FILES = ("plan.json", "locked.csv", "observed.csv", "expected.json")


def require(ok, code, where):
    if not ok:
        raise ValueError(f"{code} {where}")


def unique(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, "DUPLICATE", key)
        obj[key] = value
    return obj


def read_json(path):
    obj = json.loads(path.read_text(encoding="utf8"), object_pairs_hook=unique)
    require(isinstance(obj, dict), "SCHEMA", path.name)
    return obj


def rows(path, fields):
    with path.open(encoding="utf8", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        require(reader.fieldnames == fields, "HEADER", path.name)
        for row in reader:
            require(None not in row and None not in row.values(), "ROW", reader.line_num)
            yield row


def integer(row, field):
    require(re.fullmatch(r"-?(0|[1-9][0-9]*)", row[field]), "INTEGER", field)
    return int(row[field])


def number(row, field):
    value = float(row[field])
    require(math.isfinite(value), "NONFINITE", field)
    return value


def month(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}", value), "MONTH", value)
    dt = datetime.strptime(value, "%Y-%m").replace(tzinfo=timezone.utc)
    return int(dt.timestamp()) * 1000, dt.year * 12 + dt.month


def check_plan(plan):
    attrs = {"id", "question", "baseline", "evidence", "start", "end_exclusive",
             "expected_n", "wait_minutes"}
    require(set(plan) == attrs, "PLAN", "fields")
    for k in ("id", "question", "baseline"):
        require(isinstance(plan[k], str) and plan[k].strip(), "PLAN", k)
    require(plan["evidence"] == "historical_replay", "PLAN", "history only")
    require(type(plan["expected_n"]) is int and plan["expected_n"] > 0, "PLAN", "n")
    wait = plan["wait_minutes"]
    require(isinstance(wait, dict) and wait.keys() == ARMS.keys() and
            all(type(n) is int and 0 <= n <= 60 for n in wait.values()), "PLAN", "wait")
    start, first = month(plan["start"])
    end, stop = month(plan["end_exclusive"])
    require(end > start, "RANGE", end)
    return start, end, stop - first


def check_locks(plan, locked, start, end):
    index = {}
    for row in locked:
        item = {field: integer(row, field) for field in LOCK}
        t, cut = item["t"], item["train_cut"]
        require(t not in index, "DUPLICATE", t)
        require(start <= cut <= t < end, "RANGE", t)
        require(t % (5 * MINUTE) == 0, "GRID", t)
        for arm, prefix in ARMS.items():
            require(0 < item[prefix + "train_last"] < cut - EMBARGO, "EMBARGO", t)
            decision = item[prefix + "decision"]
            require(decision == t + plan["wait_minutes"][arm] * MINUTE, "CLOCK", t)
            require(0 < item[prefix + "feature_end"] <= decision, "LOOKAHEAD", t)
            require(item[prefix + "side"] in (-1, 1), "SIDE", t)
        index[t] = item
    require(len(index) == plan["expected_n"], "COUNT", len(index))
    return index


def summarize(index, observed):
    missing = {(t, a, d) for t in index for a in ARMS for d in DELAYS}
    groups = {f"{a}/{d}/{g}": [] for a in ARMS for d in DELAYS for g in GROUPS}
    for row in observed:
        t, arm, delay = integer(row, "t"), row["arm"], integer(row, "delay")
        key = (t, arm, delay)
        require(t in index and arm in ARMS, "UNKNOWN", key)
        require(delay in DELAYS, "DELAY", key)
        require(key in missing, "DUPLICATE", key)
        missing.remove(key)
        lock, prefix = index[t], ARMS[arm]
        due = lock[prefix + "decision"] + delay * MINUTE
        for field, clock in (("entry_at", due), ("exit_at", due + 30 * MINUTE)):
            require(0 <= integer(row, field) - clock < 10_000, "QUOTE_CLOCK", (key, field))
        p, q = integer(row, "entry"), integer(row, "exit")
        require(min(p, q) > 0, "PRICE", key)
        side = lock[prefix + "side"]
        hit = int(side * (q - p) > 0)
        require(integer(row, "hit") == hit, "HIT", key)
        bp = 10_000 * side * (q - p) / p - number(row, "funding")
        for cost in (14, 30):
            require(abs(number(row, f"net{cost}") - (bp - cost)) <= 1e-9, "COST", key)
        for group in ("all", "long" if side > 0 else "short"):
            groups[f"{arm}/{delay}/{group}"].append((hit, bp))
    if missing:
        raise ValueError(f"MISSING {min(missing)} ({len(missing)} total)")
    result = {}
    for key, values in groups.items():
        n = len(values)
        mean = math.fsum(v for _, v in values) / n if n else None
        result[key] = dict(n=n, hits=sum(h for h, _ in values),
                           net14=mean - 14 if n else None, net30=mean - 30 if n else None)
    return result


def compare(actual, expected, code):
    require(isinstance(expected, dict) and actual.keys() == expected.keys(), code, "groups")
    for group, values in actual.items():
        other = expected[group]
        require(isinstance(other, dict) and values.keys() == other.keys(), code, group)
        for k, value in values.items():
            ref = other[k]
            if value is None:
                ok = ref is None
            elif k in ("n", "hits"):
                ok = type(ref) is int and ref == value
            else:
                ok = type(ref) in (float, int) and abs(value - ref) <= 1e-9
            require(ok, code, (group, k))


def targets(stats, months):
    a = [stats[f"A/{d}/all"] for d in DELAYS]
    b = [stats[f"B/{d}/all"] for d in DELAYS]
    return {
        "per_month": a[0]["n"] / months,
        "frequency_20": a[0]["n"] >= 20 * months,
        "direction_70": all(r["hits"] * 10 >= r["n"] * 7 for r in a),
        "beats_both_delays": all(x["hits"] > y["hits"] for x, y in zip(a, b)),
        "positive_after_30bp": all(r["net30"] > 0 for r in a),
    }


def validate_evidence(case):
    plan = read_json(case / "plan.json")
    start, end, months = check_plan(plan)
    locked = list(rows(case / "locked.csv", LOCK))
    index = check_locks(plan, locked, start, end)
    observed = list(rows(case / "observed.csv", OBS))
    stats = summarize(index, observed)
    compare(stats, recount(locked, observed), "INDEPENDENT")
    return {"metrics": stats, "diagnostics": targets(stats, months)}


def validate_archive(case):
    require(not case.is_symlink() and all(
        (case / f).is_file() and not (case / f).is_symlink()
        for f in (*FILES, "review.json")), "ARCHIVE", case.name)
    if case.name == "LC03":
        require(hashlib.sha256((case / "review.json").read_bytes()).hexdigest() == LC03_REVIEW,
                "ANCHOR", case.name)
    result = validate_evidence(case)
    require(read_json(case / "plan.json")["id"] == case.name, "CASE", case.name)
    review = read_json(case / "review.json")
    hashes = {name: hashlib.sha256((case / name).read_bytes()).hexdigest() for name in FILES}
    require(review.get("sha256") == hashes, "DIGEST", case.name)
    for key in ("plan", "predictions", "outcomes", "review"):
        sha = review.get(key)
        require(isinstance(sha, str) and re.fullmatch("[0-9a-f]{40}", sha), "SOURCE", key)
    require(len({review[k] for k in ("plan", "predictions", "outcomes", "review")}) == 4,
            "SOURCE", "distinct stages")
    compare(result["metrics"], read_json(case / "expected.json"), "REGRESSION")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", type=Path, help="score an unreviewed directory locally")
    args = parser.parse_args()
    if args.draft:
        print(json.dumps(validate_evidence(args.draft), indent=2, allow_nan=False))
        return
    cases = sorted(p for p in CASES.iterdir())
    require(CASES / "LC03" in cases, "ANCHOR", "LC03 missing")
    for case in cases:
        result = validate_archive(case)
        print(case.name, "evidence OK (research only)", json.dumps(result["diagnostics"]))


if __name__ == "__main__":
    main()
