"""W13-NY-01. No state, training, remote services or future bars."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from math import fsum, isfinite
import json
import sys

F = 300000
NY = ZoneInfo("America/New_York")


def valid(v):
    return type(v) in (int,float) and isfinite(v)


def predict(req):
    k,t = req["venue"],req["t"]
    missing = dict(status="missing",side=0)
    if req["close_ms"] != t+F or req["asof_ms"]<t+F or t%F:
        return dict(missing,reason="clock")
    bars = req["history"].get(k,[])[-14:]
    if len(bars)!=14 or any(
        b.get("t")!=t+(j-13)*F or any(not valid(b.get(c)) or b[c]<=0 for c in ("c","v"))
        for j,b in enumerate(bars)
    ):
        return dict(missing,reason="price")
    past = bars[1:-1]
    if any(not valid(b.get("buy")) or not 0<=b["buy"]<=b["v"] for b in past):
        return dict(missing,reason="flow")
    time = datetime.fromtimestamp((t+F)//1000,timezone.utc).astimezone(NY)
    if time.weekday()>=5 or time.hour not in (9,10) or time.minute!=15:
        return dict(status="ready",side=0,reason="outside")
    ret = 10000*(bars[-2]["c"]/bars[0]["c"]-1)
    flow = fsum(2*b["buy"]-b["v"] for b in past)
    if abs(ret)<14-1e-8:
        return dict(status="ready",side=0,reason="inside_cost")
    if abs(flow)<=1e-8 or flow*ret>=0:
        return dict(status="ready",side=0,reason="no_divergence")
    return dict(status="ready",side=1 if ret>0 else -1,reason="divergence")


if __name__=="__main__":
    for line in sys.stdin:
        print(json.dumps(predict(json.loads(line)),allow_nan=False),flush=True)
