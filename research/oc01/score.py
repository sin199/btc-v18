"""Score only after the isolated input / decision phase. Matching never reads direction."""
from collections import defaultdict
import math
from statistics import mean, median

import numpy as np

from model import DAY, SPLITS, STEP


def rate(n, d):
    return n/d if d else None


def move(bars, t):
    x, y = bars.get(t+2*STEP), bars.get(t+12*STEP)
    return (y[3]/x[0]-1) if x and y else None


def events(bars, start, end, arrived):
    """Return opportunities, including those at times when neither policy alerted."""
    rows = []
    for t in range(start+12*STEP, end, STEP):
        if t not in bars or t-12*STEP not in bars:
            continue
        close = bars[t][3]
        anchor = bars[t-12*STEP][3]
        change = close/anchor-1
        if abs(change) < .01-1e-12:
            continue
        side = 1 if change > 0 else -1
        if not all(j in bars for j in range(t-24*STEP, t+1, STEP)):
            continue
        if any(side*(bars[j][3]/bars[j-12*STEP][3]-1) >= .01-1e-12
               for j in range(t-12*STEP, t, STEP)):
            continue
        first = next(j for j in range(t-11*STEP, t+1, STEP)
                     if side*(bars[j][3]/anchor-1) >= .0025-1e-12)
        slots = [j for j in range(t-12*STEP, t-STEP, STEP)
                 if j in arrived and first+STEP-arrived[j] >= 600_000
                 and side*(close/bars[j][3]-1) >= .0075-1e-12
                 and side*(close/bars[j+2*STEP][0]-1) >= .005-1e-12]
        rows.append(dict(e=t, direction=side, first=first, slots=slots))
    return rows


def pair(pool, sent):
    matched = {}
    for ev in pool:
        for t in ev["slots"]:
            if t in sent and t not in matched:
                matched[t] = ev
                break
    return matched


def returns(g, side):
    if g is None:
        return None, None, None
    if not side:
        return False, 0., 0.
    x, y = 1+side*.0002, (1+g)*(1-side*.0002)
    return side*g > 0, side*g*10000, side*10000*(y-x)-5*(x+y)


def descriptive(rows, name):
    vals = [x[name] for x in rows if x[name] is not None]
    return float(mean(vals)) if vals else None


def cashflows(sent, matches, calls, bars, arrived):
    result = []
    for t in sorted(sent):
        g = move(bars, t)
        ev = matches.get(t)
        r = dict(t=t, received_ms=arrived[t], matched_e=ev["e"] if ev else None,
                 event_side=ev["direction"] if ev else None, change=g,
                 abs50=abs(g) >= .005-1e-12 if g is not None else None)
        for name in ("L", "M"):
            side = calls[t][name]
            right, gross, net = returns(g, side)
            r.update({name: side, name+"_right": right, name+"_gross": gross, name+"_net": net,
                      name+"_event_right": side == ev["direction"] if ev else None})
        result.append(r)
    return result


def estimates(d):
    # Last axis = events, sent V/R, hits V/R, L-M correct count, V priceable
    def div(x, y):
        return np.divide(x, y, out=np.full(np.shape(x), np.nan), where=y > 0)
    return (div(2*d[..., 3], d[..., 0]+d[..., 1])-div(2*d[..., 4], d[..., 0]+d[..., 2]),
            div(d[..., 5], d[..., 6]))


def inference(part, daily, timing, complete):
    point = estimates(daily.sum(axis=0))
    v, r = timing
    samples = [None, None]
    if part != "F":
        n = len(daily)
        rng = np.random.default_rng({"A": 31001, "B": 31002}[part])
        start = rng.integers(0, n, (10000, (n+6)//7))
        idx = ((start[..., None]+np.arange(7)) % n).reshape(10000, -1)[:, :n]
        weights = np.zeros((len(idx), n), dtype=np.int32)
        np.add.at(weights, (np.arange(len(idx))[:, None], idx), 1)
        samples = estimates(weights @ daily)
    for num, (delta, draws) in enumerate(zip(point, samples), start=1):
        enough = complete and math.isfinite(delta)
        lo = hi = valid = None
        if draws is not None:
            values = draws[np.isfinite(draws)]
            valid = len(values)
            enough &= valid >= 9900
            if valid:
                lo, hi = np.quantile(values, [.00625, .99375])
        better = (delta > 0 if draws is None else lo is not None and lo > 0)
        if num == 1:
            enough &= min(v["hits"], r["hits"]) >= 30
            better &= v["hits"] >= r["hits"] and v["unmatched"] <= r["unmatched"]
        else:
            enough &= v["sent"] >= 100
            better &= bool(v["priced"] and v["correct_L"]/v["priced"] > .5)
        verdict = "INSUFFICIENT" if not enough else ("PASS" if better else "FAIL")
        yield dict(test=f"H{num}", delta=float(delta) if math.isfinite(delta) else None,
                   lo=lo, hi=hi, valid=valid, verdict=verdict)


def dense(start, end, calls, pool, bars, complete, out):
    opportunities = {j for ev in pool for j in ev["slots"]}
    changes = [[], []]
    for j, t in enumerate(range(start, end-12*STEP, STEP)):
        p, g = calls.get(t), move(bars, t)
        if p is None or not p["dense_ready"] or g is None:
            complete = False
            continue
        y = int(t in opportunities)
        v, r = (int(p[k]["dense"] >= 5) for k in ("V", "R"))
        l, m = int(g*p["L"] > 0), int(g*p["M"] > 0)
        dt, dd = int(v == y)-int(r == y), l-m
        changes[0].append((j, dt))
        changes[1].append((j, dd))
        out["forward"].append(dict(t=t, phase=j%13, target=y, V=v, R=r, L=p["L"], M=p["M"],
                                   change=g, right_L=l, right_M=m, timing=dt, direction=dd))
    rows = out["forward"]
    for k in ("V", "R"):
        out["confusion"].append(dict(policy=k, **{
            tag: sum(x[k] == pred and x["target"] == label for x in rows)
            for tag, pred, label in (("tp", 1, 1), ("fp", 1, 0), ("fn", 0, 1), ("tn", 0, 0))}))
    v, r = out["confusion"]
    for name, pairs in zip(("timing", "direction"), changes):
        vals = []
        for phase in range(13):
            xs = [d for j, d in pairs if j % 13 == phase]
            product = math.prod(1+.75*d for d in xs)
            vals.append(product)
            out["factors"].append(dict(test=name, phase=phase, n=len(xs),
                                       gains=xs.count(1), losses=xs.count(-1), factor=product))
        diff = [d for _, d in pairs]
        eligible = complete and any(diff)
        better = mean(vals) >= 40 and sum(diff) > 0
        if name == "timing":
            eligible &= bool(opportunities)
            better &= v["tp"] > r["tp"] and v["fp"] <= r["fp"]
        verdict = "INSUFFICIENT" if not eligible else ("PASS" if better else "FAIL")
        out["dense_tests"].append(dict(test=name, n=len(diff), eligible_events=sum(bool(e["slots"]) for e in pool),
                                       positive_slots=len(opportunities), abs50=sum(abs(x["change"]) >= .005-1e-12
                                       for x in rows), gains=diff.count(1), losses=diff.count(-1),
                                       delta=rate(sum(diff), len(diff)), E=mean(vals) if complete else None,
                                       verdict=verdict))



def evaluate(part, bars, calls, arrived, issues):
    start, end = SPLITS[part]
    out = defaultdict(list)
    n = (end-start)//STEP - 12
    grid = range(start, end-12*STEP, STEP)
    complete = (not issues and len(calls) == n and
                all(t in calls and calls[t]["ready"] for t in grid))
    pool = events(bars, start, end, arrived)
    unknown = sum(not all(j in bars for j in range(t-24*STEP, t+1, STEP))
                  for t in range(start+12*STEP, end, STEP))
    out["quality"].append(dict(planned=n, recorded=len(calls), unknown_ends=unknown,
                                issues=len(issues), complete=complete))
    out["issues"] = list(issues)
    for t in grid:
        row = dict(t=t, arrived_ms=arrived.get(t))
        p = calls.get(t, {})
        for k in ("ready", "dense_ready", "L", "M"):
            row[k] = p.get(k)
        for k in ("V", "R"):
            for key in ("rank", "level", "reason", "fire", "dense"):
                row[k+"_"+key] = p.get(k, {}).get(key)
        out["decisions"].append(row)
    daily = np.zeros((math.ceil((end-start)/(DAY*STEP)), 7), dtype=np.int64)

    def day(t):
        return (t-start)//(DAY*STEP)

    for ev in pool:
        daily[day(ev["e"]), 0] += 1
    for j, key in enumerate(("V", "R")):
        sent = {t for t in grid if t in calls and calls[t][key]["fire"]}
        matches = pair(pool, sent)
        reverse = {ev["e"]: t for t, ev in matches.items()}
        ledger = cashflows(sent, matches, calls, bars, arrived)
        out["alerts"].extend(dict(policy=key, **r) for r in ledger)
        leads = []
        for ev in pool:
            t = reverse.get(ev["e"])
            lead = (ev["first"]+STEP-arrived[t])/1000 if t is not None else None
            if t is not None:
                leads.append(lead)
                daily[day(ev["e"]), 3+j] += 1
            out["events"].append(dict(policy=key, e=ev["e"], first=ev["first"],
                                      side=ev["direction"], slots=len(ev["slots"]), t=t, lead_s=lead))
        for r in ledger:
            daily[day(r["t"]), 1+j] += 1
            if j == 0 and r["change"] is not None:
                daily[day(r["t"]), 5] += int(r["L_right"])-int(r["M_right"])
                daily[day(r["t"]), 6] += 1
        for s in ("L", "M"):
            for which in ("all", "long", "short", "flat"):
                subset = [x for x in ledger if which == "all" or
                          x[s] == {"long": 1, "short": -1, "flat": 0}[which]]
                priced = [x for x in subset if x["change"] is not None]
                wins = sum(x[s+"_right"] for x in priced)
                out["direction"].append(dict(policy=key, method=s, side=which, n=len(subset),
                    priced=len(priced), correct=wins, accuracy=rate(wins, len(priced)),
                    event_correct=sum(bool(x[s+"_event_right"]) for x in subset),
                    gross_bp=descriptive(priced, s+"_gross"), net_bp=descriptive(priced, s+"_net")))
        h, a, e = len(matches), len(sent), len(pool)
        record = dict(policy=key, sent=a, events=e, feasible=sum(bool(x["slots"]) for x in pool),
                      hits=h, missed=e-h, unmatched=a-h, precision=rate(h, a), recall=rate(h, e),
                      f1=rate(2*h, a+e), lead_median_s=median(leads) if leads else None,
                      priced=sum(x["change"] is not None for x in ledger),
                      abs50=descriptive(ledger, "abs50"),
                      correct_L=sum(bool(x["L_right"]) for x in ledger),
                      correct_M=sum(bool(x["M_right"]) for x in ledger))
        for side, field in ((1, "up"), (-1, "down")):
            record[field+"_events"] = sum(x["direction"] == side for x in pool)
            record[field+"_hits"] = sum(x["direction"] == side for x in matches.values())
        out["timing"].append(record)
    out["tests"].extend(inference(part, daily, out["timing"], complete))
    if part == "F":
        dense(start, end, calls, pool, bars, complete, out)
    return out
