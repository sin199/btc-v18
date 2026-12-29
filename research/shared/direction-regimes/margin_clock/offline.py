"""Read-only offline replay, Python standard library. Uses derived inputs and frozen scores, no fitting."""
from bisect import bisect_left, bisect_right, insort
from collections import Counter, deque, defaultdict
from decimal import Decimal
from hashlib import file_digest
from pathlib import Path
from math import isclose
import csv
import gzip

from index_gap.chronology_quick import prices
from .audit_limits import audit as limits

HERE = Path(__file__).resolve().parent
BEGIN, BREAK, END = 1701388800000, 1780272000000, 1796083200000
STEP = 60000
WIDTH = 120*86400000


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def rows(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt", encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def verify():
    seen = set()
    for manifest in ["REVIEW", "INPUTS", "QUICK"]:
        for line in (HERE/(manifest+".sha256")).read_text().splitlines():
            h, rel = line.split("  ", 1)
            path = (HERE/rel).resolve()
            require(path not in seen and path.is_relative_to(HERE.parent), rel)
            with path.open("rb") as f:
                require(file_digest(f, "sha256").hexdigest() == h, "revision: "+rel)
            seen.add(path)
    print("Checked files", len(seen))


def history(home, age, warm):
    # All accepted and rejected observations. Market eligibility comes from the released screen.
    series = deque(warm)
    ordered = sorted(v for at, v in series)
    require(all(BEGIN-WIDTH <= at < BEGIN for at, v in series), "earlier history only")
    require(all(a[0] < b[0] for a, b in zip(warm, warm[1:])), "warmup chronology")
    sent = {}
    last = 0
    cursor = BEGIN
    for row in rows(home/"calendar"/("screen-"+str(age)+".csv.gz")):
        d, code, n, ge, v = map(int, (row["d"], row["reason"], row["n"], row["ge"], row["net15"]))
        require(d == cursor and 1 <= code <= 9, "all five-minute slots")
        cursor += STEP*5
        if code <= 3:
            require(n == ge == -1, "excluded eligibility")
            continue
        while series and series[0][0] < d-WIDTH:
            at, old = series.popleft()
            j = bisect_left(ordered, old)
            require(ordered[j] == old, "rank expiry")
            ordered.pop(j)
        require(len(ordered) == n and n-bisect_left(ordered, abs(v)) == ge, "rolling rank")
        stop = BREAK if d < BREAK else END
        if d+36*STEP > stop:
            reason = 4
        elif n < 4096:
            reason = 5
        elif v == 0:
            reason = 6
        elif ge >= 180:
            reason = 7
        elif d-last < STEP*60:
            reason = 8
        else:
            reason = 9
            last = d
            sent[d] = v
        require(reason == code, ("issue rule", age, d))
        insort(ordered, abs(v))
        series.append((d, abs(v)))
    require(cursor == END, "full screening period")
    return sent


def check_calendar(home):
    warm = defaultdict(list)
    for r in rows(home/"calendar/warmup.csv.gz"):
        warm[int(r["age"])].append((int(r["d"]), abs(int(r["net15"]))))
    old = {}
    for r in rows(home.parent/"index_gap/chronology-lock/decisions.csv"):
        if r["arm"] == "P" and r["kept"] == "1":
            old[int(r["t"])+STEP] = int(r["side"])
    issued = {}
    for age in (5, 15, 10085):
        j = history(home, age, warm[age])
        back = dict(old)
        for line in rows(home/"locked/calls.csv"):
            if int(line["age"]) != age:
                continue
            at, arm = int(line["d"]), line["arm"]
            if arm == "P":
                require(back.pop(at) == int(line["O"]), "P60")
            else:
                require(arm == "J" and j.pop(at) == int(line["net15"]), "J rank")
            for which in ("B", "X"):
                x = int(line["score_"+which])
                require(int(line[which]) == (x > 0)-(x < 0), "signed forecast")
            issued[age, arm, at] = line
        require(not back and not j, "missing decisions")
    print("Screen rows", (END-BEGIN)//(5*STEP)*3, "locked slots", len(issued))
    return issued


def reprice(home, issued, first):
    money = {int(r["event_ms"]): Decimal(r["mark"])*Decimal(r["rate"])*100
             for r in rows(home.parent/"onset_clock/settlements.csv")}
    times = sorted(money)
    counts = defaultdict(Counter)
    for (age, arm, d), r in issued.items():
        for w in (2, 5):
            q = d+w*STEP
            a, x = first(q)
            b, y = first(q+30*STEP)
            cash = sum((money[t] for t in times[bisect_right(times, a):bisect_right(times, b)]), Decimal(0))
            names = ["B", "X", "net", "opposite", "fade", "trend", "buy", "sell"]
            if arm == "P":
                names.append("O")
            for name in names:
                sign = int(r[name])
                key = r["window"], arm, age, w, name
                for side in (("all", "long" if sign == 1 else "short") if sign else ("all",)):
                    t = counts[(*key, side)]
                    t["n"] += 1
                    if sign and x and y:
                        t["ok"] += 1
                        t["right"] += int((y-x)*sign > 0)
                        t["net7"] += ((y-x-cash)*sign*10000 - 7*(x+y))/x
                        t["net15bp"] += ((y-x-cash)*sign*10000 - 15*(x+y))/x
    checked = 0
    totals = {}
    for r in rows(home/"results/summary.csv"):
        key = r["window"], r["arm"], int(r["age"]), int(r["wait"]), r["method"], r["side"]
        t = counts.pop(key, Counter())
        for label, field in [("n", "n"), ("right", "right"), ("ok", "priced")]:
            require(t[label] == int(r[field]), (key, field))
        for field in ("net7", "net15bp"):
            if t["ok"]:
                require(isclose(float(t[field]/t["ok"]), float(r[field]), rel_tol=0, abs_tol=1e-9),
                        (key, field))
            else:
                require(not r[field], "unpriced")
        if key[2] == 5 and r["method"] in ("O", "X", "B", "fade"):
            totals[key] = f'{t["right"]}/{t["n"]}'
        checked += 1
    require(not counts and checked == 612, "whole report")
    print("Direction and cost summaries", checked)
    for window in ("primary", "recent"):
        for arm in ("P", "J"):
            for w in (2, 5):
                k = (window, arm, 5, w)
                print(window, arm, w, "min",
                      *(f'{s} {totals[(*k, "X", s)]}' for s in ("all", "long", "short")),
                      "B", totals[(*k, "B", "all")], "fade", totals[(*k, "fade", "all")])


if __name__ == "__main__":
    verify()
    price = prices()
    slots = check_calendar(HERE)
    reprice(HERE, slots, price)
    print(limits(HERE, price))
    print("PASS")
