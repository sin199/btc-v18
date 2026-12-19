"""Alternative implementation using NumPy ranks, event masks and direct cost identities.

Only the constants are shared with the live predictor. All ledger comparisons are offline.
"""
import argparse
import csv
from fractions import Fraction
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from model import SPLITS, STEP, WARM


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def table(folder, name):
    path = folder/(name+".csv")
    if not path.exists() and not path.with_suffix(".csv.gz").exists():
        return []
    f = path.open("r") if path.exists() else gzip.open(path.with_suffix(".csv.gz"), "rt")
    with f:
        return list(csv.DictReader(f))


def close(x, y):
    if y is None:
        check(x == "", (x, y))
    else:
        np.testing.assert_allclose(float(x), y, rtol=0, atol=2e-8)


def historical(root):
    candles, invalid = {}, set()
    with gzip.open(root/"history.jsonl.gz", "rt") as stream:
        for line in stream:
            pack = json.loads(line)
            if "body" not in pack:
                continue
            check(hashlib.sha256(pack["body"].encode()).hexdigest() == pack["sha256"], "body")
            for fields in json.loads(pack["body"]).get("data", []):
                stamp = int(fields[0])
                o, h, l, c, contract, v, value = map(float, fields[1:8])
                item = (o, h, l, c, v)
                if (fields[8] != "1" or not (h >= max(o,c) >= min(o,c) >= l > 0 and v > 0)
                        or abs(.01*contract-v) > 1e-7 or not l-.01 <= value/v <= h+.01
                        or (stamp in candles and candles[stamp] != item)):
                    invalid.add(stamp)
                candles[stamp] = item
    return {k: v for k, v in candles.items() if k not in invalid}


def prospective(root):
    candles = {}
    receipts = {}
    for path in sorted(root.glob("h[0-9][0-9].jsonl.gz")):
        with gzip.open(path, "rt") as stream:
            for line in stream:
                r = json.loads(line)
                s, t = r["snapshot"], r["t"]
                if s and s["status"] == "ready" and s["created_ms"] <= t+360000:
                    b = s["bar"]
                    check(b["t"] == t and b["available_ms"] <= s["created_ms"], "observation")
                    candles[t] = tuple(b[x] for x in ("o","h","l","c","v"))
                if r["ack"] and r["proof"] and r["decision"]:
                    ack = r["ack"]["proof_synced_ms"]
                    if t+STEP <= r["decision"]["recorded_ms"] <= r["proof"]["completed_ms"] <= ack <= t+360000:
                        receipts[t] = ack
    return candles, receipts


def flags(metric):
    w = np.lib.stride_tricks.sliding_window_view(metric, 73)
    ranks = np.full(len(metric), -1)
    valid = np.isfinite(w).all(axis=1)
    ranks[72:] = np.where(valid, np.sum(w[:, :-1] < w[:, -1:], axis=1), -1)
    return ranks


def pressure(a):
    _, h, l, c, v = np.rint(a.T*1e8).astype('int64')
    r = sum(Fraction(int(w)*int(2*z-x-y), int(x-y))
            for x, y, z, w in zip(h, l, c, v) if x != y)
    return (r > 0)-(r < 0)


def stream_scores(k, start, end, candles, received, dest):
    origin = WARM if k == "F" else start-86400000
    ts = np.arange(origin, end, STEP)
    bars = np.array([candles.get(t, [np.nan]*5) for t in ts])
    first = (start-origin)//STEP
    ix = np.arange(first, len(ts)-12)
    rec = table(dest, "decisions")
    check(len(rec) == len(ix), "decision count")
    o, h, l, c, v = bars.T
    ranks = {"V": flags(v), "R": flags((np.rint(h*1e8)-np.rint(l*1e8))/np.rint(o*1e8))}
    sent = {"V": [], "R": []}
    tally = {"V": 0, "R": 0}
    quiet = {"V": -1, "R": -1}
    signs, scores, received_at = {}, {}, {}
    for i, row in zip(ix, rec):
        t = int(ts[i])
        check(t == int(row["t"]), "timestamp")
        arrival = received.get(t) if k == "F" else t+315000
        if t % 14400000 == 0 or arrival is None:
            tally = {"V": 0, "R": 0}
        if arrival is None:
            check(not row["arrived_ms"], "fabricated receipt")
            continue
        check(int(row["arrived_ms"]) == arrival, "arrival")
        received_at[i] = arrival
        ready = ranks["V"][i] >= 0
        L = pressure(bars[i-2:i+1]) if ready else 0
        M = int(np.sign(c[i]-c[i-12])) if ready else 0
        check((int(row["L"]), int(row["M"])) == (L, M), ("sign", t))
        signs[i] = L, M
        for name, values in ranks.items():
            x = values[i]
            if x < 0 or t < quiet[name]:
                tally[name] = 0
            else:
                tally[name] = max(tally[name]+(2 if x >= 58 else -1), 0)
            level = tally[name]
            check(int(row[name+"_level"]) == level, ("level", t, name))
            check(row[name+"_fire"] == str(level >= 5), ("alarm", t, name))
            if level >= 5:
                sent[name].append(i)
                tally[name] = 0
                quiet[name] = max(t+7*STEP, (t//14400000+1)*14400000)
            if min(values[i-3:i+1]) >= 0:
                # Reflected walk equals the maximum of its suffix sums, including zero.
                step = [2 if y >= 58 else -1 for y in values[i-3:i+1]]
                final = max(sum(step[j:]) for j in range(5))
                check(int(row[name+"_dense"]) == final, ("dense", t))
                scores[i, name] = int(final >= 5)
    return bars, ts, first, sent, signs, scores, received_at


def reconcile(k, dest, bars, ts, first, sent, signs, scores, received):
    o, _, _, c, _ = bars.T
    pct = np.r_[np.zeros(12), c[12:]/c[:-12]-1]
    spikes = np.where(abs(pct) >= .01-1e-12, np.sign(pct), 0)
    early = set()
    events = []
    for e in np.flatnonzero(spikes):
        if e < first+12 or not np.isfinite(c[e-24:e+1]).all():
            continue
        s = int(spikes[e])
        if s in spikes[e-12:e]:
            continue
        fire = e-12+np.flatnonzero(s*(c[e-12:e+1]/c[e-12]-1) >= .0025-1e-12)[0]
        choices = [i for i in range(e-12, e-1) if i in received
                   and ts[fire]+STEP-received[i] >= 600000
                   and s*(c[e]/c[i]-1) >= .0075-1e-12
                   and s*(c[e]/o[i+2]-1) >= .005-1e-12]
        events.append((e, s, fire, choices))
        early.update(choices)
    days = (ts-ts[first])//86400000
    n = max(days)+1
    totals = np.zeros((7, n), int)
    for e, *_ in events:
        totals[0, days[e]] += 1
    for j, policy in enumerate(("V", "R")):
        alarms = sent[policy]
        unused = set(alarms)
        pairs = {}
        reference = [x for x in table(dest, "events") if x["policy"] == policy]
        check(len(events) == len(reference), "event count")
        for (e, sign, f, choices), row in zip(events, reference):
            check(int(row["e"]) == ts[e] and int(row["side"]) == sign
                  and int(row["first"]) == ts[f] and int(row["slots"]) == len(choices), "event")
            possible = unused.intersection(choices)
            if possible:
                i = min(possible)
                unused.remove(i)
                pairs[i] = e
                check(ts[i] == int(row["t"]), "match")
                totals[3+j, days[e]] += 1
            else:
                check(row["t"] == "", "spurious match")
        ledger = [x for x in table(dest, "alerts") if x["policy"] == policy]
        check(len(alarms) == len(ledger), "sent")
        for i, row in zip(alarms, ledger):
            totals[1+j, days[i]] += 1
            check(ts[i] == int(row["t"]), "entry key")
            g = c[i+12]/o[i+2]-1
            if not np.isfinite(g):
                check(not row["change"], "missing price")
                continue
            close(row["change"], g)
            if j == 0:
                totals[6, days[i]] += 1
                totals[5, days[i]] += int(signs[i][0]*g > 0)-int(signs[i][1]*g > 0)
            for side, method in zip(signs[i], ("L", "M")):
                gross = side*g*10000
                net = gross-7*(2+g)+side*.001*g if side else 0
                check(side == int(row[method]) and row[method+"_right"] == str(gross > 0), "side")
                close(row[method+"_gross"], gross)
                close(row[method+"_net"], net)
        timing = table(dest, "timing")[j]
        check(int(timing["sent"]) == len(alarms) and int(timing["hits"]) == len(pairs), "counts")
    if k != "F":
        rng = np.random.default_rng(31001 if k == "A" else 31002)
        begin = rng.integers(n, size=(10000, (n+6)//7))
        draw = np.column_stack([(begin[:, j//7]+j%7) % n for j in range(n)])
        e, v, r, hv, hr, diff, count = np.vstack([col[draw].sum(axis=1) for col in totals])
        with np.errstate(invalid="ignore", divide="ignore"):
            metrics = (2*hv/(e+v)-2*hr/(e+r), diff/count)
        for row, metric in zip(table(dest, "tests"), metrics):
            finite = metric[np.isfinite(metric)]
            check(int(row["valid"]) == len(finite), "bootstrap count")
            if len(finite):
                lo, hi = np.percentile(finite, [.625, 99.375])
                close(row["lo"], lo)
                close(row["hi"], hi)
    else:
        results = table(dest, "forward")
        expected = [i for i in sorted(received) if (i, "R") in scores
                    and np.isfinite(c[i+12]/o[i+2])]
        check(len(results) == len(expected), "dense coverage")
        factors = np.ones((2, 13))
        for i, row in zip(expected, results):
            g = c[i+12]-o[i+2]
            target = int(i in early)
            check(ts[i] == int(row["t"]) and target == int(row["target"]), "forward label")
            dt = (scores[i, "V"]-scores[i, "R"])*(2*target-1)
            dd = int(g*signs[i][0] > 0)-int(g*signs[i][1] > 0)
            check((dt, dd) == (int(row["timing"]), int(row["direction"])), "paired difference")
            factors[:, (i-first)%13] *= [1+.75*dt, 1+.75*dd]
        for row, ev in zip(table(dest, "dense_tests"), factors.mean(axis=1)):
            if row["E"]:
                close(row["E"], ev)
    print(k, "checked", len(received), "decisions,", len(events), "events,",
          sum(map(len, sent.values())), "alerts", flush=True)


def run(root, dest):
    for r in table(dest, "inputs"):
        check(hashlib.sha256((root/r["file"]).read_bytes()).hexdigest() == r["sha256"], r["file"])
    archive = historical(root) if (dest/"A").exists() else None
    for k, (start, end) in SPLITS.items():
        if not (dest/k).exists():
            continue
        candles, receipt = prospective(root) if k == "F" else (archive, {})
        reconcile(k, dest/k, *stream_scores(k, start, end, candles, receipt, dest/k))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("dest", type=Path)
    run(**vars(ap.parse_args()))
