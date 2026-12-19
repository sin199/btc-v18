"""OC-01 and OC-01F. No label, fitting, network or historical reference input."""
from datetime import datetime, timezone
from pathlib import Path
from fractions import Fraction
import hashlib
import json
import math

STEP = 300_000
DAY = 288
DEADLINE = 60_000
HERE = Path(__file__).resolve().parent
RUN_SHA = "a327928e31139f6dc177c6ca663b79b7d6e8366df373f73754a8906ff1428211"
FROZEN = {"plan.md": "002585bf5815692501c8e8142a101546239436236feecefe93dec15b5edc8f0e",
          "forward.md": "709523cdb6c63c69d91fbf39aef28d2fe81d49fd8580cb8cb1acd4ade06a16b4"}


def ms(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())*1000


A = ms("2023-01-01")
B = ms("2024-01-01")
END = ms("2024-10-01")
WARM = ms("2026-12-18T10:10")
F = WARM + 96*STEP
FIN = WARM + DAY*STEP
SPLITS = {"A": (A, B), "B": (B, END), "F": (F, FIN)}


def need(ok, label):
    if not ok:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)+"\n").encode()


def identity():
    sources = {n: digest((HERE/n).read_bytes()) for n in (*FROZEN, "model.py", "observe.py")}
    need(all(sources[n] == h for n, h in FROZEN.items()), "plan changed")
    return dict(run=RUN_SHA, sources=sources, start=F, end=FIN, decisions=180)


def valid(o, h, l, c, v):
    return (all(math.isfinite(x) and x > 0 for x in (o, h, l, c, v))
            and l <= min(o, c) <= max(o, c) <= h)


def from_snapshot(snapshot, t):
    b = snapshot.get("bar")
    need(snapshot["close_ms"] == t+STEP and snapshot["venue"] == "okx", "snapshot key")
    if snapshot["status"] != "ready" or b is None:
        return None
    need(b["venue"] == "okx" and b["kind"] == "observed" and b["t"] == t, "bar key")
    if not t+STEP <= b["available_ms"] <= snapshot["created_ms"] <= t+STEP+DEADLINE:
        return None
    row = (b["o"], b["h"], b["l"], b["c"], b["v"])
    return row if valid(*row) else None


def state():
    return {name: dict(level=0, last=0) for name in ("V", "R")}


def metric(row, name):
    # Use decimal ticks before subtracting to preserve equal ranges on different prices.
    return row[4] if name == "V" else (round(row[1]*1e8)-round(row[2]*1e8))/round(row[0]*1e8)


def advance(value, rank):
    return max(0, value + (2 if rank >= 58 else -1))


def sign(x):
    return int(x > 0) - int(x < 0)


def decide(t, window, prev):
    """window is exactly t-75*STEP through t, including the just closed bar."""
    need(t % STEP == 0 and len(window) == 76, "wrong lookback")
    ok = all(row is not None for row in window[-73:])
    full = ok and all(row is not None for row in window[:3])
    result = dict(t=t, ready=ok, dense_ready=full, L=0, M=0)
    if ok:
        pressure = 0
        for row in window[-3:]:
            _, h, l, c, v = [round(x*1e8) for x in row]
            if h > l:
                pressure += Fraction(v*(2*c-h-l), h-l)
        result.update(L=sign(pressure), M=sign(window[-1][3]-window[-13][3]))
    for name in ("V", "R"):
        last = prev[name]["last"]
        level = 0 if t % (48*STEP) == 0 else prev[name]["level"]
        rank = dense = None
        if ok:
            values = [metric(row, name) if row is not None else None for row in window]
            rank = sum(x < values[-1] for x in values[-73:-1])
            if full:
                dense = 0
                for j in range(72, 76):
                    dense = advance(dense, sum(x < values[j] for x in values[j-72:j]))
        if not ok:
            reason = "gap"
        elif last and last//(48*STEP) == t//(48*STEP):
            reason = "block"
        elif last and t-last <= 6*STEP:
            reason = "cooldown"
        else:
            reason = "active"
        level = advance(level, rank) if reason == "active" else 0
        fire = level >= 5
        result[name] = dict(rank=rank, level=level, reason=reason, fire=fire, dense=dense,
                            last=t if fire else last)
    return result


def update(previous, prediction):
    return {n: dict(level=0 if not prediction or prediction[n]["fire"] else prediction[n]["level"],
                    last=prediction[n]["last"] if prediction else previous[n]["last"]) for n in ("V", "R")}

