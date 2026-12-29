"""Only pre-receipt events are read. A cutoff itself is excluded, even for tied trades."""
from pathlib import Path
import sys

import numpy as np
from .schedule import HERE, check, verify, read, save

LOW = 120000
HIGH = 300000
BUFFER = 15000
NEVER = HIGH+1


def crossed(price, upper, lower, direction):
    return (1000*upper >= 1001*price) if direction == 1 else (1000*lower <= 999*price)


def live(price, direction, stream, receive):
    """A forward reader. Stop before the buffer. False means cancel this slot, no refill."""
    if price <= 0 or direction not in (-1, 1):
        return False
    observed = False
    for ms, high, low in stream:
        if ms >= receive-BUFFER:
            break
        if crossed(price, high, low, direction):
            return False
        observed = True
    return observed


def interval(price, sign, records):
    # Per observed update, the first receipt that can see it is ms + BUFFER + 1.
    if price <= 0 or sign not in (-1, 1) or len(records) == 0:
        return NEVER, NEVER
    start = min(NEVER, max(LOW, int(records[0][0])+BUFFER+1))
    for ms, high, low in records:
        if ms >= HIGH-BUFFER:
            break
        if crossed(price, high, low, sign):
            return start, min(NEVER, max(start, int(ms)+BUFFER+1))
    return start, NEVER


def unpack(path):
    with np.load(path, allow_pickle=False) as z:
        clocks = z["d"].copy()
        anchors = z["anchor"].copy()
        cuts = z["pre_bounds"].copy()
        values = np.array([np.cumsum(z["pre_"+tag], dtype=np.int64)
                           for tag in ("ms", "high", "low")]).T
    check(len(clocks) == len(anchors) == len(cuts)-1 and cuts[0] == 0 and cuts[-1] == len(values),
          "prefix dimensions")
    return {int(t): (int(a[0]), int(a[1]), values[cuts[j]:cuts[j+1]])
            for j, (t, a) in enumerate(zip(clocks, anchors, strict=True))}


def run(dest):
    verify("PINS", "LOCK", "BEFORE")
    data = unpack(HERE/"market/before.npz")
    out = []
    for r in read(HERE/"lock/calls.csv"):
        t, sign = int(r["d"]), int(r["X"])
        offset, ref, tape = data.pop(t)
        check(-60000 <= offset < 0 and ref > 0, "reference")
        check(len(tape) and 0 <= tape[0, 0] <= tape[-1, 0] < HIGH and
              np.all(np.diff(tape[:, 0]) > 0) and np.all(np.diff(tape[:, 1]) >= 0) and
              np.all(np.diff(tape[:, 2]) <= 0), "prefix order")
        start, expires = interval(ref, sign, tape)
        start2, reverse = interval(ref, -sign, tape)
        check(start == start2, "observed")
        for cutoff, side in ((expires, sign), (reverse, -sign)):
            for horizon in {LOW, HIGH, start-1, start, cutoff-1, cutoff}:
                if LOW <= horizon <= HIGH:
                    check(live(ref, side, tape, horizon) == (start <= horizon < cutoff), "causal cutoff")
        out.append({**r, "anchor_ms": t+offset, "anchor": ref, "available": start,
                    "expires": expires, "reverse_expires": reverse,
                    "fast": int(start <= LOW < expires), "slow": int(start <= HIGH < expires)})
    check(not data, "one record per slot")
    save(dest, out)
    print("locked", len(out), "availability and expiry checks")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
