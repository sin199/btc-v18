"""W12-NY-01. Stateless, no fitted parameters or external data."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import json
import math
import sys

F = 300_000
NY = ZoneInfo("America/New_York")


def predict(q):
    t = q["t"]
    if t % F or q["close_ms"] != t + F or q["asof_ms"] < t + F:
        return dict(side=0, status="missing", reason="clock")
    h = q["history"].get(q["venue"], [])[-13:]
    if len(h) != 13 or any(
        r.get("t") != t-(12-j)*F or
        any(type(r.get(f)) not in (int, float) or not math.isfinite(r[f]) or r[f] <= 0
            for f in ("v", "c")) for j,r in enumerate(h)
    ):
        return dict(side=0, status="missing", reason="history")
    close = datetime.fromtimestamp((t+F)//1000, timezone.utc).astimezone(NY)
    if close.weekday() >= 5 or (close.hour, close.minute) != (9,15):
        return dict(side=0, status="ready", reason="outside")
    change = 10000*(h[-1]["c"]/h[0]["c"]-1)
    side = (1 if change>0 else -1) if abs(change)>=14-1e-8 else 0
    return dict(side=side, status="ready", score=change, reason="trend" if side else "inside_cost")


if __name__=="__main__":
    for line in sys.stdin:
        print(json.dumps(predict(json.loads(line)),allow_nan=False),flush=True)
