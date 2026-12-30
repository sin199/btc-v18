"""Second scoring path. Dense clocks and Decimal bills, reading no predictions from the reports."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import csv
from decimal import Decimal
import gzip
import json
from math import isclose
from pathlib import Path
import sys

import numpy as np
from receipt_path.audit_source import restore
from receipt_path.check_grid import dense, seconds

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
F = ROOT/"receipt_path"
W = ("primary", "recent")
C = ("Swap", "Wait")
RULES = ("USD", "X", "B", "fade", "Long", "Short", "Match", "Raw", "FX", "Local", "Week", "Slow")
TIMES = (2, 5)
T = 180001
SIDES = ("all", "long", "short")


def read(file):
    with (gzip.open(file, "rt") if file.suffix == ".gz" else file.open()) as f:
        return list(csv.DictReader(f))


def expect(ok, context):
    if not ok:
        raise ValueError(context)


def near(a, b, context):
    expect(isclose(float(a), float(b), abs_tol=3e-10, rel_tol=1e-11), (context, a, b))


def pick(row, rule):
    return 1 if rule == "Long" else -1 if rule == "Short" else int(row[rule])


def quote(d, minutes, endpoint, rates, times):
    open_at, price, finish_at, last, pre, when, trigger = map(int, endpoint)
    # The frozen data have no flat or unavailable endpoint. Never drop a defective row.
    lag = minutes*60000
    expect(price > 0 and last > 0 and price != last and d+lag <= open_at < d+lag+10000
           and d+lag+1800000 <= finish_at < d+lag+1810000, ("quotes", d, minutes))
    actual = 1 if last > price else -1
    early = actual if pre < 0 and 300 <= when < 1800 and trigger == actual else 0
    j = bisect_right(times, open_at)
    event = times[j] if j < len(times) and times[j] <= finish_at else 0
    expect(bisect_right(times, finish_at)-j <= 1, "funding")
    move = Decimal(10000)*(last-price)/price
    funding = rates.get(event, Decimal(0))*1_000_000/price
    close_and_open = Decimal(price+last)/price
    return dict(entry=price, end=last, entry_ms=open_at, end_ms=finish_at, pre_sec=pre, hit_sec=when,
                first_side=trigger, event=event, actual=actual, early=early, move=move,
                fee=funding, turnover=close_and_open)


def sweep(calls):
    rates = {int(r["event_ms"]): Decimal(r["mark"])*Decimal(r["rate"])
             for r in read(ROOT/"onset_clock/settlements.csv")}
    times = sorted(rates)
    d_list = [int(r["d"]) for r in calls]
    with np.load(F/"market/after.npz", allow_pickle=False) as z:
        entry, end = [restore(z, k, ("ms", "price")) for k in ("entry", "end")]
        h, lo = z["high"], z["low"]
        expect(np.array_equal(z["d"], d_list), "response dates")
    with np.load(F/"market/before.npz", allow_pickle=False) as z:
        ref = z["anchor"][:, 1]
        expect(np.array_equal(z["d"], d_list), "reference dates")
    shape = (2, 2, len(RULES), 2)
    available = np.zeros(shape, dtype=int)
    totals = np.zeros((*shape, T), dtype=np.int16)
    answer = {}
    info = {}
    previous = {(int(a["d"]), int(a["minutes"])): a for a in read(F/"results/endpoints.csv.gz")}
    for idx, (r, report) in enumerate(zip(calls, read(HERE/"lag/paths.csv.gz"), strict=True)):
        d = int(r["d"])
        expect(d == int(report["d"]), "decision")
        a, p = dense(entry[idx])
        b, q = dense(end[idx])
        # Use only two complete receipt horizons for the directional audit.
        full = seconds(d, a, p, b, q, ref[idx], h[idx], lo[idx])
        for t, m in [(0, 2), (-1, 5)]:
            calc = quote(d, m, full[t], rates, times)
            answer[d, m] = calc
            for name, v in calc.items():
                if isinstance(v, Decimal):
                    near(previous[d, m][name], v, (d, name))
                else:
                    expect(int(previous[d, m][name]) == v, (d, name))
        present = (p > 0) & (q > 0)
        ok = [(p < q) & present, (q < p) & present]
        two = [int(x.sum()) for x in ok]
        info[d] = two
        for name, val in zip(["up_ms", "down_ms", "flat_ms", "missing_ms"],
                             [*two, (present & (p == q)).sum(), (~present).sum()], strict=True):
            expect(int(report[name]) == int(val), (d, name))
        for k in ("X", "USD", "Raw"):
            expect(two[int(int(r[k]) < 0)] == int(report[k+"_ms"]), (d, k))
        wi = W.index(r["window"])
        for j, k in enumerate(RULES):
            sign = pick(r, k)
            expect(sign in (-1, 1), ("no side", d, k))
            side = int(sign < 0)
            for ci, cal in enumerate(C):
                if int(r[cal]):
                    totals[wi, ci, j, side] += ok[side]
                    available[wi, ci, j, side] += 1
    with np.load(HERE/"lag/totals.npz", allow_pickle=False) as z:
        expect(tuple(z["rules"]) == RULES and tuple(z["windows"]) == W and tuple(z["calendars"]) == C
               and tuple(z["sides"]) == ("long", "short") and z["low"] == 120000 and z["high"] == 300000,
               "clock axes")
        expect(np.array_equal(available, z["alerts"]) and np.array_equal(totals, z["counts"]), "dense clocks")
    for v in read(HERE/"lag/uniform.csv"):
        wi, ci, k = W.index(v["window"]), C.index(v["calendar"]), RULES.index(v["rule"])
        t = totals[wi, ci, k].sum(axis=0)
        delta = t-totals[wi, ci, 1].sum(axis=0)
        n = available[wi, ci, k]
        met = (totals[wi, ci, k] >= np.ceil(7*n[:, None]/10)).all(axis=0)
        for field, x in dict(n=n.sum(), issued=n.sum(), long=n[0], short=n[1], worst=min(t), best=max(t),
                             first=t[0], last=t[-1], min_change=delta.min(), max_change=delta.max(),
                             better_ms=(delta > 0).sum(), equal_ms=(delta == 0).sum(), worse_ms=(delta < 0).sum(),
                             target_ms=(met & (n.sum() >= (600 if wi == 0 else 120))).sum()).items():
            expect(int(v[field]) == x, (v["rule"], field))
    return answer, info


def summarize(calls, quotes):
    report = {(int(r["d"]), r["calendar"], int(r["minutes"])): r
              for r in read(HERE/"results/ledger.csv.gz")}
    tables = defaultdict(Counter)
    for r in calls:
        d = int(r["d"])
        for cal in C:
            if not int(r[cal]):
                continue
            for m in TIMES:
                q = quotes[d, m]
                led = report[d, cal, m]
                base = int(r["X"]) == q["actual"]
                for k in RULES:
                    direction = pick(r, k)
                    hit = direction == q["actual"]
                    correct_early = direction == q["early"]
                    lag = "5" if k == "Slow" else ("10080" if k == "Week" else "0")
                    fallback = k not in RULES[1:6] and not int(r["source_"+lag])
                    gross = q["move"]*direction
                    cost = q["fee"]*direction
                    stats = dict(n=1, issued=1, priced=1, flat=0, funded=int(q["event"] > 0),
                                 correct=int(hit), early_hits=int(correct_early), fallback=int(fallback),
                                 same=int(direction == int(r["X"])), opposite_X=int(direction != int(r["X"])),
                                 fixed=int(hit and not base), spoiled=int(base and not hit),
                                 gross=gross, funding=cost, net7=gross-cost-q["turnover"]*7,
                                 net15=gross-cost-q["turnover"]*15)
                    if k == "USD":
                        for name in ("actual", "early", "entry_ms", "entry", "end_ms", "end", "event"):
                            expect(q[name] == int(led[name]), (d, name))
                        for name in ("correct", "fixed", "spoiled", "gross", "funding", "net7", "net15"):
                            near(led[name], stats[name], (d, name))
                        for name in ("X", "USD", "B", "Raw", "source_0"):
                            expect(led[name] == r[name], (d, name))
                    for side in ("all", "long" if direction > 0 else "short"):
                        for month in ("", r["month"]):
                            tables[r["window"], cal, m, k, side, month].update(stats)
    seen = set()
    for file in ("months.csv.gz", "summary.csv"):
        for r in read(HERE/"results"/file):
            key = (r["window"], r["calendar"], int(r["minutes"]), r["rule"], r["side"], r.get("month", ""))
            expect(key not in seen, "repeated result")
            seen.add(key)
            row = tables[key]
            n = row["n"]
            expect(n == int(r["n"]), (key, "size"))
            if n == 0:
                expect(not r["accuracy"] and not r["net7"], (key, "empty"))
                continue
            for name, v in row.items():
                near(r[name], v/n if isinstance(v, Decimal) else v, (key, name))
            near(r["accuracy"], row["correct"]/n, key)
            near(r["delta_vs_X"], (row["fixed"]-row["spoiled"])/n, key)
    expect(len(seen) == (36+2)*2*2*12*3 and len(report) == 3400, "complete tables")
    return tables


def check_waves(calls):
    waves = read(ROOT/"premium/market/waves.csv.gz")
    counters = defaultdict(Counter)
    links = set()
    for w in W:
        for cal in C:
            subset = [r for r in calls if r["window"] == w and int(r[cal])]
            d = [int(r["d"]) for r in subset]
            for a in waves:
                if a["window"] != w:
                    continue
                t, side = int(a["touch"]), int(a["side"])
                for m in TIMES:
                    for sec in (0, 59):
                        # Search forward from the earliest permissible decision.
                        l = t+1000*sec-(30+m)*60000
                        j = bisect_left(d, l)
                        if j < len(d) and d[j] <= l+25*60000:
                            r = subset[j]
                            links.add((w, cal, m, sec, t, side, d[j], int(r["X"]), int(r["USD"])))
                        else:
                            r = None
                        for wave in ("all", "up" if side > 0 else "down"):
                            counter = counters[w, cal, m, sec, wave]
                            counter["n"] += 1
                            if r is None:
                                counter["absent"] += 1
                                continue
                            for k in RULES:
                                ok = pick(r, k) == side
                                counter[k] += int(ok)
                                counter[k+"_extra"] += int(ok and int(r["X"]) != side)
                                counter[k+"_lost"] += int(not ok and int(r["X"]) == side)
    rows = read(HERE/"results/waves.csv")
    expect(len(rows) == 2*2*2*2*3*12, "wave rows")
    for r in rows:
        key = (r["window"], r["calendar"], int(r["minutes"]), int(r["offset"]), r["wave"])
        c = counters[key]
        k = r["rule"]
        for name, x in dict(n=c["n"], hits=c[k], missed=c["n"]-c[k], absent=c["absent"],
                            opposite=c["n"]-c[k]-c["absent"], extra=c[k+"_extra"], lost=c[k+"_lost"]).items():
            expect(int(r[name]) == x, (key, k, name))
        near(r["recall"], c[k]/c["n"], key)
    edges = {(r["window"], r["calendar"], int(r["minutes"]), int(r["offset"]),
              int(r["touch"]), int(r["direction"]), int(r["d"]), int(r["X"]), int(r["USD"]))
             for r in read(HERE/"results/links.csv")}
    expect(edges == links, "link identities")
    return len(edges)


def bootstrap(records):
    rng = np.random.default_rng(30122601)
    ix = rng.choice(30, (20000, 30), replace=True)
    months = sorted({k[-1] for k in records if k[0] == "primary" and k[-1]})
    expect(len(months) == 30, "decision months")
    for row in read(HERE/"results/paired.csv"):
        cal, m = row["calendar"], int(row["minutes"])
        def monthly(k, var="correct"):
            return np.asarray([records["primary", cal, m, k, "all", mo][var] for mo in months])
        versus = RULES[1:-1] if row["comparison"] == "best" else [row["comparison"]]
        den = monthly("USD", "n")
        ref = monthly("USD")
        singles = np.stack([monthly(k) for k in versus])
        diff = (ref.sum()-singles.sum(axis=1).max())/den.sum()
        # Gather sampled months individually instead of a dot product with counts.
        simulated = np.min([(ref-v)[ix].sum(axis=1) for v in singles], axis=0)/den[ix].sum(axis=1)
        lo, hi = np.percentile(simulated, [1.25, 98.75])
        for field, value in (("delta", diff), ("low", lo), ("high", hi)):
            near(row[field], value, (cal, m, field))
    for m in TIMES:
        block = [records["primary", "Swap", m, "USD", side, ""] for side in SIDES]
        expect(block[0]["issued"] >= 600 and min(r["issued"] for r in block[1:]) >= 100, "budget")
        expect(all(r["correct"]*10 < 7*r["n"] for r in block), "failed accuracy")
    expect(not json.loads((HERE/"results/decision.json").read_text())["passed"], "decision")


def run(dest):
    calls = read(HERE/"lock/calls.csv")
    endpoints, info = sweep(calls)
    totals = summarize(calls, endpoints)
    links = check_waves(calls)
    bootstrap(totals)
    report = dict(alarms=len(info), clocks=T*len(info), prices=len(endpoints)*2,
                  endpoints=len(endpoints), count_cells=T*2*2*12*2, summaries=len(totals),
                  links=links, bootstrap_draws=20000, errors=0)
    with dest.open("x") as f:
        print(json.dumps(report, indent=2, sort_keys=True), file=f)
    print(report)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
