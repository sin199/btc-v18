"""Independent ID joins, integer barriers, reconstructed labels and coverage. No scorer import."""
from bisect import bisect_left
from collections import Counter, defaultdict
import csv
import gzip
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
import sys

Q = Path(__file__).resolve().parent
P = Q.parent
D = P.parent
ROOT = D.parent
M = 60000
S = 1638316800000
T = 1701388800000


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def read(path):
    with (gzip.open(path, "rt") if path.suffix == ".gz" else path.open()) as f:
        return list(csv.DictReader(f))


def integer(row):
    return {k: int(v) if v.lstrip("-").isdigit() else v for k, v in row.items()}


def market(bars, cache):
    import numpy as np
    minute = np.load(bars/"perp.npy", mmap_mode="r", allow_pickle=False)
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        delay, price, flag = [z[k] for k in ["delay", "price", "suspect"]]
    rank = {r["date"]: r for r in read(ROOT/"index_gap/rank-days.csv")}
    detail = {int(r["start"]): integer(r) for r in read(Q/"source/extract.csv")}
    requests = {int(r["start"]) for r in read(Q/"bins.csv")}
    actual, tape, different, days = {}, {}, set(), set()
    for day in read(Q/"source/days.csv"):
        name = day["date"]
        check(name not in days and all(day[k] == rank[name][k] for k in ("records", "bytes", "sha256", "verified")),
              ("day data", name))
        days.add(name)
        with np.load(cache/(name+"-"+day["key"]+".npz"), allow_pickle=False) as data:
            records = data["trades"]
        check(sha256(records.tobytes()).hexdigest() == day["trades"] and len(records) == int(day["selected"]), name)
        for t in sorted(u for u in requests if detail[u]["day"] == name):
            h = detail[t]
            i = bisect_left(records[:, 0], h["first_id"])
            a = records[i:i+h["count"]]
            check(t not in tape and sha256(a.tobytes()).hexdigest() == h["hash"] and
                  a[0, 1] == h["first_ms"] >= t and a[-1, 1] == h["last_ms"] < t+M and
                  a[-1, 0] == h["last_id"], ("raw segment", t))
            v = tuple(map(int, [a[0, 2], max(a[:, 2]), min(a[:, 2]), a[-1, 2], len(a)]))
            check(v == tuple(h[k] for k in ("open", "high", "low", "close", "count")), ("OHLC", t))
            actual[t], tape[t] = v, a
            if tuple(minute[(t-S)//M, [0, 1, 2, 3, 6]]) != v:
                different.add(t)
    check(set(detail) == requests == set(tape) and len(days) == 173, "all decoded stamps")
    check(different == {int(r["start"]) for r in read(Q/"results/anomalies.csv")}, "discrepancies")
    return minute, price, delay, flag, tape, actual


def extreme(value, start):
    if value >= (start*501+499)//500:
        return 1
    return -int(value <= start*499//500)


def first_hit(values, start, side=None):
    for idx, ms, px in values:
        sign = extreme(int(px), start)
        if sign and (side is None or sign == side):
            return int(idx), int(ms), int(px), sign
    return 0, 0, 0, 0


def recheck(r, series):
    bars, price, delay, flag, tape, actual = series
    d, planned = r["d"], r["received"]
    j = (planned-T)//M
    x, y = int(price[j]), int(price[j+30])
    e = planned+int(delay[j])
    check((e, x, planned+30*M+int(delay[j+30]), y) ==
          tuple(r[k] for k in ("entry_ms", "entry", "end_ms", "end")), "endpoints")
    segment = flag[(d-T)//M-1:j+31]
    changed = bool(segment.any())
    check(changed == r["restored"] and max(delay[j], delay[j+30]) < 10000, "restoration")

    def quote(t):
        return actual[t] if changed else bars[(t-S)//M]

    start = int(quote(d-M)[3])
    prior = any(extreme(int(quote(t)[i]), start) for i in (1, 2) for t in range(d, planned, M))
    idx = ms = px = polarity = 0
    step = low = high = -1
    for m in range(30):
        t = planned+m*M
        line = quote(t)
        sides = {extreme(int(line[i]), x) for i in [2, 1]}-{0}
        if not sides:
            continue
        step = m
        if changed or len(sides) == 2 or (m == 5 and not prior):
            idx, ms, px, polarity = first_hit(tape[t], x)
            check(polarity in sides, (d, "first hit in tape"))
            low = high = ms-e
        else:
            polarity = sides.pop()
            low, high = max(0, t-e), t-e+59999
        break
    check((prior, step, polarity, idx, ms, px, low, high) == tuple(r[k] for k in (
        "prior", "step", "sign", "first_id", "first_ms", "first_px", "low_ms", "high_ms")), ("first path", d))
    if r["touch"]:
        t = r["touch"]
        ref = int(bars[(r["anchor"]-S)//M, 0])
        j = (r["anchor"]-T)//M
        need = flag[j:j+31].any() or (t-planned)//M in (5, 30)
        a, b, c, v = first_hit(tape[t], ref, r["direction"]) if need else (0, 0, 0, 0)
        check((ref, a, b, c, int(not need or v != 0)) ==
              tuple(r[k] for k in ("ref", "wave_id", "wave_ms", "wave_px", "verified")), "wave tick")


def summarize(r, prediction, counts):
    hit = r["sign"] != 0
    counts.update(n=1, prior=r["prior"], hit=hit, none=not hit, early=r["early"], sustained=r["sustained"],
                  added=r["sustained"] > r["was_sustained"], removed=r["sustained"] < r["was_sustained"],
                  matched=r["wave"], excluded=bool(r["touch"]) and not r["wave"], before_anchor=r["before_anchor"])
    if prediction:
        correct = prediction == r["sign"]
        final = prediction == r["actual"]
        counts.update(first_ok=correct, final_ok=final, first_only=correct and not final,
                      final_only=final and not correct, early_ok=correct and r["early"],
                      sustained_ok=correct and r["sustained"], same_wave=r["wave"] and r["direction"] == prediction)


def review(series=None):
    paths = [integer(r) for r in read(Q/"results/paths.csv.gz")]
    old = {int(r["d"]): integer(r) for r in read(D/"lock/calls.csv") if r["Swap"] == "1"}
    alerts = {int(r["d"]): integer(r) for r in read(P/"lock/signals.csv")}
    pairs = {int(r["d"]): int(r["match"]) for r in read(P/"matched.csv") if int(r["match"])}
    events = {int(r["touch"]): integer(r) for r in read(ROOT/"premium/market/waves.csv.gz")
              if r["window"] in {"primary", "recent"}}
    check(len(events) == 13418+2479, "independent event population")
    touches = sorted(events)
    totals, joins, keys = defaultdict(Counter), defaultdict(dict), set()
    for r in paths:
        k, w, m, t, d = (r[f] for f in ("rule", "window", "lag", "treated", "d"))
        key = k, m, t
        check(key not in keys and m in (2, 5), key)
        keys.add(key)
        c = old[t] if k == "Original" else alerts[t]
        pred = c["X"] if k == "Original" else c["Lead"] if k == "Lead" else 0
        check((pred, c["month"], c["window"], pairs[t] if k == "Control" else t, d+M*m) ==
              tuple(r[z] for z in ("pred", "month", "window", "d", "received")), "roster")
        check((t in pairs and k != "Original") == r["paired"], "pair")
        if series is not None:
            recheck(r, series)
        check(r["actual"] == ((r["end"] > r["entry"])-(r["end"] < r["entry"])), "final direction")
        timely = not r["prior"] and r["sign"] != 0 and r["low_ms"] >= 300000
        check(r["early"] == timely and r["sustained"] == (timely and r["sign"] == r["actual"]), "early label")
        e = r["entry_ms"]
        i = bisect_left(touches, e+300000-59999)
        q = touches[i] if i < len(touches) and touches[i] <= e+1800000 else 0
        if q and events[q]["window"] != w:
            q = 0
        check(q == r["touch"], "candidate wave")
        linked = False
        if q:
            check((r["anchor"], r["direction"]) == (events[q]["anchor"], events[q]["side"]), "independent event")
            lo, hi = (r["wave_ms"]-e,)*2 if r["wave_ms"] else (q-e, q+59999-e)
            check((lo, hi) == (r["left_ms"], r["right_ms"]), "lead bounds")
            linked = bool(r["verified"] and 300000 <= lo and hi <= 1800000)
        check(linked == r["wave"] and (linked and r["received"] <= r["anchor"]) == r["before_anchor"], "link")
        for stage in ("wave", "before_anchor"):
            if r[stage]:
                p = joins[w, m, k, stage]
                check(q not in p, "duplicate event")
                p[q] = r["pred"]
        options = [(k, pred)]
        if k == "Original":
            options.append(("USD", old[t]["USD"]))
        if k == "Lead" and t in pairs:
            options.append(("Matched", pred))
        for label, sign in options:
            summarize(r, sign, totals[w, m, label, "all"])
            if sign:
                summarize(r, sign, totals[w, m, label, "long" if sign > 0 else "short"])
    expect = {(k, m, t) for k, book in [("Original", old), ("Lead", alerts), ("Control", pairs)]
              for t in book for m in (2, 5)}
    check(keys == expect, "all times")
    for r in read(Q/"results/summary.csv"):
        c = totals.pop((r["window"], int(r["minutes"]), r["rule"], r["side"]))
        for k, v in c.items():
            check(int(r[k]) == v, (r["rule"], k, v, r[k]))
        if r["rule"] != "Control":
            for key, denom in (("on_hit", "hit"), ("on_all", "n")):
                check(isclose(float(r[key]), c["first_ok"]/c[denom], abs_tol=1e-13), key)
    check(not totals, "all summaries")
    frames = set()
    for item in read(Q/"results/overlap.csv"):
        a, b = (joins[item["window"], int(item["minutes"]), k, item["stage"]] for k in ("Original", "Lead"))
        requested = {"all": 0, "up": 1, "down": -1}[item["group"]]
        counts = Counter()
        for t, event in events.items():
            if event["window"] != item["window"] or requested and requested != event["side"]:
                continue
            x, y = a.get(t), b.get(t)
            good_x, good_y = x == event["side"], y == event["side"]
            counts.update(n=1, both=bool(x and y), neither=not x and not y, only_old=bool(x and not y),
                          only_new=bool(y and not x), old_ok=good_x, new_ok=good_y,
                          old_opposite=bool(x and not good_x), new_opposite=bool(y and not good_y),
                          old_missed=not good_x, new_missed=not good_y, correct_both=good_x and good_y)
        check(all(int(item[k]) == v for k, v in counts.items()), "overlap")
        frames.add(tuple(item[k] for k in ("window", "minutes", "stage", "group")))
    check(len(frames) == 24, "all event panels")
    return dict(paths=len(paths), events=len(events), event_panels=len(frames),
                raw_minutes=len(series[4]) if series is not None else 0, errors=0)


if __name__ == "__main__":
    args = list(map(Path, sys.argv[1:]))
    if len(args) not in (0, 2):
        raise SystemExit("optional: BARS VERIFIED_TRADE_CACHE")
    print(json.dumps(review(market(*args) if args else None), indent=2, sort_keys=True))
