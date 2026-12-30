"""Standard-library cross-check from published feature rows and evidence. No optimizer or network."""
from collections import Counter, defaultdict
import csv
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from math import exp, fsum, isclose, log
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
DOLLAR = "X USD Raw FX Local Match Week Slow".split()
SETS = dict(X=["X"], pair=["X", "USD"], prior=["X", "B"], dollar=DOLLAR,
            plus_B=DOLLAR+["B"], plus_fade=DOLLAR+["B", "fade"], free=[])
CAL = ("Wait", "Swap")
WINDOWS = ("primary", "recent")


def check(ok, context):
    if not ok:
        raise ValueError(context)


def read(name):
    f = HERE/name
    with (gzip.open(f, "rt") if f.suffix == ".gz" else f.open()) as handle:
        return list(csv.DictReader(handle))


def digests(names):
    count = 0
    for name in names:
        for line in (HERE/(name+".sha256")).read_text().splitlines():
            h, x = line.split("  ", 1)
            path = (HERE/x).resolve()
            check(path.is_relative_to(HERE.parent) and sha256(path.read_bytes()).hexdigest() == h, x)
            count += 1
    return count


def predict(params, features):
    center = [max(-4., min(4., (x-m)/s)) for x, m, s in
              zip(features, params["mean"], params["scale"], strict=True)]

    def chance(weights):
        z = fsum(a*b for a, b in zip(weights, [1., *center], strict=True))
        return 1./(1.+exp(-z))
    return round((chance(params["up"])-chance(params["down"]))*10**8)


def gap(row, key):
    btc, fx, spot, perp = [int(row[k]) for k in ("btc", "fx", "spot", "perp")]
    if key == "Local":
        value = spot/perp
    elif key == "Raw":
        value = btc/(10**6*perp)
    elif key == "FX":
        value = 10**8/fx
    else:
        value = 100*btc/(fx*perp)
    return 10000*log(value)


def forecasts(calls):
    coeff = json.loads((HERE/"lock/models.json").read_text())
    fits = {v["block"]: v["fits"] for v in coeff["blocks"]}
    base = {int(r["d"]): [float(r[k]) for k in coeff["X"]] for r in read("lock/base.csv.gz")}
    quotes = {(int(r["d"]), int(r["lag"]), int(r["ago"])): r for r in read("lock/quotes.csv.gz")}
    count = 0
    for d, r in calls.items():
        scores = fits[int(r["block"])]
        for k in ["X", "B", "USD", "Match", "Raw", "FX", "Local", "Slow", "Week"]:
            lag = dict(Slow=5, Week=10080).get(k, 0)
            extras, used = [], k
            prices = [quotes[d, lag, ago] for ago in (0, 15, 60)]
            for q in prices:
                check(int(q["edge"]) == (d-60000*(1+lag))//300000*300000-int(q["ago"])*60000,
                      ("clock", d))
            good = all(p["btc_ok"] == p["local_ok"] == "1" and 0 <= int(p["fx_age"]) <= 30 for p in prices)
            check(int(r["source_"+str(lag)]) == good and all(int(p["use"]) == good for p in prices), d)
            if k not in ["B", "X"]:
                if not good:
                    used = "X"
                elif k != "Match":
                    a, b, c = [gap(q, k) for q in prices]
                    extras = [a, a-b, a-c]
            x = base[d][:len(coeff["B"])] if k == "B" else base[d]+extras
            val = predict(scores[used], x)
            check(abs(int(r["score_"+k])-val) <= 1 and (val > 0)-(val < 0) == int(r[k]), (k, d))
            count += 1
    return count


def capacity(categories):
    # A relaxation, allowing unlimited wrong predictions for padding the sample size.
    count = Counter()
    for (x, can, first, last), n in categories.items():
        count[0 if can else x, first, last] += n
    bound = 0
    a, b = count[0, 1, -1], count[0, -1, 1]
    up = count[1, 1, 1]+count[0, 1, 1]
    down = count[-1, -1, -1]+count[0, -1, -1]
    for i in range(a+1):
        for j in range(b+1):
            right_up = up+min(count[1, 1, -1]+i, count[1, -1, 1]+j)
            right_dn = down+min(count[-1, -1, 1]+b-j, count[-1, 1, -1]+a-i)
            bound = max(bound, right_up*10//7+right_dn*10//7)
    return min(sum(count.values()), bound)


def certificate(rows, groups):
    verify = Counter()
    sides, right = Counter(), Counter()
    flips = 0
    for r in rows:
        x, flex, a, b, count, up, down = [int(r[k]) for k in
                                          ("X", "flexible", "at2", "at5", "available", "long", "short")]
        check(min(up, down) >= 0 and up+down <= count, "allocation")
        verify[x, flex, a, b] += count
        for sign, n in [(1, up), (-1, down)]:
            if sign != x:
                check(flex or not n, "illegal switch")
                flips += n
            sides[sign] += n
            right[sign, 2] += n*(a == sign)
            right[sign, 5] += n*(b == sign)
    check(verify == groups, "supply")
    for sign in (1, -1):
        check(sides[sign] >= 100 and
              min(right[sign, 2], right[sign, 5])*10 >= sides[sign]*7, "side accuracy")
    return sum(sides.values()), flips


def funds(allowed, endpoints, rate):
    out = []
    for sign in allowed:
        net = []
        for item in endpoints:
            v = Decimal(item["gross"])-Decimal(item["funding"])
            amount = Decimal(item["end"])/Decimal(item["entry"])+1
            net.append(int(item["USD"])*sign*v-rate*amount)
        out.append((*net, sum(net)/2))
    return [max(series) for series in zip(*out, strict=True)]


def bounds(calls, prices):
    plans = defaultdict(list)
    for z in read("bounds/certificate.csv"):
        plans[z["calendar"], z["menu"], z["task"]].append(z)
    claims = read("bounds/capacity.csv")
    cost = {(r["calendar"], r["menu"], int(r["each_bp"])): r for r in read("bounds/cost_bound.csv")}
    check(len(claims) == 14 and len(cost) == 28, "bounds")
    for row in claims:
        cal, menu = row["calendar"], row["menu"]
        bucket = Counter()
        fee = {7: [], 15: []}
        original, upper = Counter(), Counter()
        for d, r in calls.items():
            if r[cal] != "1" or r["window"] != "primary":
                continue
            allowed = {int(r[k]) for k in SETS[menu]} if SETS[menu] else {1, -1}
            x = int(r["X"])
            q = [prices[d, cal, m] for m in (2, 5)]
            a, b = [int(e["actual"]) for e in q]
            bucket[x, int(len(allowed) == 2), a, b] += 1
            for m, truth in [(2, a), (5, b)]:
                original[m] += int(x == truth)
                upper[m] += int(truth in allowed)
            for rate in fee:
                fee[rate].append(funds(allowed, q, rate))
        cap = capacity(bucket)
        expect_flex = sum(n for (_, flex, _, _), n in bucket.items() if flex)
        check(int(row["flexible"]) == expect_flex and int(row["capacity"]) == cap, ("capacity", cal, menu, cap))
        check((int(row["upper2"]), int(row["upper5"])) == (upper[2], upper[5]), "marginal cap")
        size, _ = certificate(plans[cal, menu, "capacity"], bucket)
        check(cap == size, "bound attained")
        for n in (600, 725):
            key = f"flips{n}"
            if not row[key]:
                check(cap < n, "infeasible")
                continue
            seen, changes = certificate(plans[cal, menu, key], bucket)
            # Removal cannot raise the count of right predictions. A switch adds at most one per lag.
            need = (7*n+9)//10-min(original.values())
            check(n == seen and changes == need == int(row[key]), ("flip bound", cal, menu))
        for rate, scores in fee.items():
            published = cost[cal, menu, rate]
            for name, series in zip(["early", "late", "shared_upper"], zip(*scores, strict=True), strict=True):
                bound = sum(sorted(series, reverse=True)[:600])/600
                check(isclose(float(published[name]), float(bound), abs_tol=1e-10), name)
    return len(plans), len(cost)


def attribution(calls, prices):
    n = 0
    for r in read("bounds/marginal.csv"):
        subset = [c for c in calls.values() if c["window"] == r["window"] and c[r["calendar"]] == "1"]
        diff = [c for c in subset if c[r["old"]] != c[r["new"]]]
        good = sum(c[r["new"]] == prices[int(c["d"]), r["calendar"], int(r["minutes"])]["actual"] for c in diff)
        checks = dict(n=len(subset), changed=len(diff), fixed=good, spoiled=len(diff)-good, delta=2*good-len(diff),
                      overlap_X_Match=sum(c["X"] != c["Match"] for c in diff),
                      J=sum(c["arm"] == "J" for c in diff), P=sum(c["arm"] == "P" for c in diff))
        check(all(int(r[k]) == x for k, x in checks.items()), ("pair", r))
        n += 1
    for r in read("results/changes.csv"):
        def keep(c):
            kind = r["group"]
            return dict(all=True, usable=c["source_0"] == "1", fallback=c["source_0"] == "0",
                        X_short=c["X"] == "-1", X_long=c["X"] == "1",
                        both_short=c["X"] == c["B"] == "-1", both_long=c["X"] == c["B"] == "1",
                        split=c["X"] != c["B"], raw_disagrees=c["Raw"] != c["USD"], changed=c["X"] != c["USD"])[kind]
        count = Counter()
        for d, c in calls.items():
            if c["window"] == r["window"] and c[r["calendar"]] == "1" and keep(c):
                y = prices[d, r["calendar"], int(r["minutes"])]["actual"]
                count.update(n=1, up=int(c["USD"] == "1"), down=int(c["USD"] == "-1"),
                             changed=int(c["USD"] != c["X"]), fixed=int(c["USD"] == y != c["X"]),
                             spoiled=int(c["X"] == y != c["USD"]), right_X=int(c["X"] == y),
                             right_raw=int(c["Raw"] == y), right_USD=int(c["USD"] == y))
        count["net"] = count["fixed"]-count["spoiled"]
        check(all(int(r[k]) == v for k, v in count.items()), "change attribution")
        n += 1
    return n


def persistent(calls):
    records = read("lag/paths.csv.gz")
    tests = 0
    for row in read("lag/persistent.csv"):
        count = Counter()
        for z in records:
            c = calls[int(z["d"])]
            x = int(c["X"])
            agree = c["X"] == c["B"]
            if row["window"] != c["window"] or c[row["calendar"]] == "0" or not dict(
                    all=True, X_long=x > 0, X_short=x < 0, agree_short=agree and x < 0,
                    agree_long=agree and x > 0)[row["group"]]:
                continue
            early, late = [z[k] == c["USD"] for k in ("start", "finish")]
            old = z["start"] == z["finish"] == c["X"]
            opposite = int(z["down_ms" if x > 0 else "up_ms"]) == 180001
            new_all, old_all = int(z["USD_ms"]) == 180001, int(z["X_ms"]) == 180001
            count.update(n=1, changed=c["USD"] != c["X"], both=early and late, neither=not (early or late),
                         both_X=old, continuous_X=old_all, always_wrong_X=opposite,
                         unanimous_wrong=opposite and agree, rescued=new_all and opposite,
                         rescued_unanimous=new_all and opposite and agree,
                         ruined=int(z["USD_ms"]) == 0 and old_all, continuous=new_all, no_success=z["USD_ms"] == "0")
        check(all(int(row[k]) == v for k, v in count.items()), "persistence")
        tests += 1
    return tests


def run():
    calls = {int(r["d"]): r for r in read("lock/calls.csv")}
    prices = {(int(r["d"]), r["calendar"], int(r["minutes"])): r for r in read("results/ledger.csv.gz")}
    check(len(calls) == 1084 and len(prices) == 3400, "complete")
    scores = forecasts(calls)
    feasible, costs = bounds(calls, prices)
    checks = attribution(calls, prices)
    groups = persistent(calls)
    brief = dict(predictions=scores, feasible_certificates=feasible, cost_bounds=costs, pair_rows=checks,
                 stability_groups=groups, errors=0)
    for minutes in (2, 5):
        batch = [r for (_, cal, m), r in prices.items() if m == minutes and cal == "Swap" and r["window"] == "primary"]
        nums = dict(n=len(batch), correct=sum(r["USD"] == r["actual"] for r in batch),
                    X=sum(r["X"] == r["actual"] for r in batch), early=sum(r["USD"] == r["early"] for r in batch))
        print(minutes, nums)
        brief[f"minute_{minutes}"] = nums
    print(json.dumps(brief, ensure_ascii=False, indent=2, sort_keys=True))
    return brief


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--digests":
        files = digests([p.stem for p in sorted(HERE.glob("*.sha256"))])
        print("Checked", files, "digest entries")
    elif len(sys.argv) != 1:
        raise SystemExit("optional flag: --digests")
    run()
