"""Use intervals and rank counts instead of the state machine. Also check every event prefix."""
from bisect import bisect_left, bisect_right
from collections import Counter
import csv
import json
from pathlib import Path
from random import Random
import sys

from .timeline import route

HERE = Path(__file__).resolve().parent
M = 60_000


def check(ok, label):
    if not ok:
        raise ValueError(label)


def intervals(stream):
    pt = sorted(r["d"] for r in stream if r["arm"] == "P")
    jt = sorted(r["d"] for r in stream if r["arm"] == "J")
    first_offers = set()
    for index, left in enumerate(pt[::2]):
        i = bisect_right(jt, left)
        if i < len(jt) and (index*2+1 == len(pt) or jt[i] < pt[index*2+1]):
            first_offers.add(jt[i])
    out = []
    for r in stream:
        t = r["d"]
        before = bisect_left(pt, t)
        if r["arm"] == "P":
            slot = before//2 + 1
            if before % 2 == 0:
                action = "first"
            else:
                action = "replaced" if bisect_left(jt, t) > bisect_right(jt, pt[before-1]) else "wait"
        else:
            slot = (bisect_right(pt, t)+1)//2
            if before < len(pt) and t == pt[before]:
                action = "tie"
            elif not before % 2:
                action = "closed"
            else:
                action = "offer" if t in first_offers else "full"
        out.append(dict(**r, slot=slot, action=action))
    return out


def trials():
    rng = Random(29122615)
    count = 0
    cases = [([], []), ([0], [0, 60]), ([0, 60], [0, 60]), ([60, 240], [0, 120, 180, 300]),
             ([0, 60, 120, 180], [59, 120, 180])]
    for _ in range(500):
        cases.append((rng.sample(range(100), rng.randrange(50)), rng.sample(range(100), rng.randrange(50))))
    for p, j in cases:
        stream = [dict(d=60*M*t, arm=a) for a, ts in (("P", p), ("J", j)) for t in ts]
        stream.sort(key=lambda r: (r["d"], r["arm"] == "J"))
        check(list(route(stream)) == intervals(stream), "synthetic")
        count += 1
    for bad in [[("J", 60), ("P", 60)], [("P", 60), ("P", 119)], [("P", 120), ("J", 119)]]:
        try:
            list(route([dict(d=t*M, arm=arm) for arm, t in bad]))
        except ValueError:
            continue
        raise ValueError("accepted corrupt order")
    return count


def audit(path):
    runs = trials()
    with (HERE.parent/"margin_clock/locked/calls.csv").open() as f:
        raw = [r for r in csv.DictReader(f) if r["age"] == "5"]
    with path.open() as f:
        written = list(csv.DictReader(f))
    offset = 0
    result = {}
    for w in ("primary", "recent"):
        stream, history, keep = [], [], False
        for r in sorted((r for r in raw if r["window"] == w), key=lambda r: (int(r["d"]), {"P": 0, "J": 1}[r["arm"]])):
            xx = 0
            if r["arm"] == "P":
                score = abs(int(r["score_X"]))
                prev = sorted(history[-40:])
                if len(history) % 2:
                    xx = int(not keep)
                else:
                    keep = score > 0 and (not prev or score > prev[len(prev)//2])
                    xx = int(keep)
                history.append(score)
            event = {k: r[k] for k in ("window", "arm", "month", "X", "B", "O", "fade")}
            stream.append(dict(**event, d=int(r["d"]), XX=xx))
        target = intervals(stream)
        snap = written[offset:offset+len(stream)]
        check([{k: str(v) for k, v in e.items()} for e in target] == snap, "ledger match")
        offset += len(stream)
        # Compare each prefix against the interval reconstruction on the entire stream.
        for n in range(1, len(stream)+1):
            check(list(route(iter(stream[:n]))) == target[:n], "revised earlier action")
        counts = Counter(r["action"] for r in target)
        complete = len(history)//2
        for i in range(1, complete+1):
            slot = [r for r in target if r["slot"] == i]
            check(sum(r["action"] in ("wait", "offer") for r in slot) == 1, "budget")
            check(sum(r["XX"] for r in slot) == 1, "old pair")
        result[w] = dict(events=len(target), actions=counts, complete=complete,
                         tail_offers=counts["offer"]+counts["wait"]-complete)
    check(offset == len(written), "extra rows")
    return {"prefixes": offset, "trials": runs, "rejected": 3, "windows": result}


if __name__ == "__main__":
    record = audit(Path(sys.argv[1]))
    with Path(sys.argv[2]).open("x") as f:
        json.dump(record, f, indent=2, sort_keys=True)
        f.write("\n")
