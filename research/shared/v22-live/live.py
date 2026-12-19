"""Frozen prospective schedule, feature gate, first decision and scoring. All times UTC ms."""
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import numpy as np
import collect
from collect import M, F, H, DAY
import feed
import forecast

DIR = Path(__file__).resolve().parent
BRANCH = "research/v22-live-25c8726"
REF = "refs/heads/" + BRANCH
BEGIN = int(datetime(2026, 12, 19, 17, tzinfo=timezone.utc).timestamp()) * 1000
END = BEGIN + 28 * DAY
SLOTS = range(BEGIN, END, H)
EXIT = 35 * M
GRACE = EXIT + DAY
FINAL = SLOTS[-1] + GRACE
CHOSEN = ("SIGNAL", "ABSTAIN")
MODEL_HASH = "c19c007c55dbdb6ed5cfbf5074ca7fd411aaa1c665678e97a2fcc71aff340d9f"
assert __debug__ and feed.sha(DIR/"model.json") == MODEL_HASH
MODEL = json.loads((DIR/"model.json").read_bytes())
PARAMS = tuple(np.array(MODEL[k]) for k in ("mu", "sd", "coef"))


def stamp(t):
    return datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def folder(t):
    assert t in SLOTS
    return DIR/"records"/stamp(t)[:10]/stamp(t)[11:13]


def read(path):
    return json.loads(path.read_bytes()) if path.exists() else None


def url(t, closing=False):
    # Only as-of bars, even when the call is delayed.
    assert t in SLOTS
    after, limit = (t + EXIT, 6) if closing else (t, 288)
    return ("https://www.okx.com/api/v5/market/candles?instId=BTC-USDT-SWAP"
            f"&bar=5m&after={after}&limit={limit}")


def parse(t, request, closing=False):
    """Fail closed on duplicate/off-grid records, stale bars or a late response."""
    low, high = (t + EXIT, t + GRACE) if closing else (t, t + 3*M)
    if (request["url"] != url(t, closing) or request["status"] != 200 or request["exit"]
            or not low*10**6 <= request["start_ns"] <= request["end_ns"] < high*10**6):
        return {}
    raw = request["body"]
    assert request["sha256"] == sha256(raw.encode()).hexdigest()
    begin, end = (t+F, t+EXIT) if closing else (t-DAY, t)
    seen = {}
    try:
        doc = json.loads(raw)
        if doc["code"] != "0":
            return {}
        for row in doc["data"]:
            epoch = int(row[0])
            if epoch in seen or epoch % F or not begin <= epoch < end:
                return {}
            seen[epoch] = row
    except (KeyError, IndexError, TypeError, ValueError):
        return {}
    return {k: r for k, r in seen.items() if collect.usable(r)}


def features(t, rows):
    if len(rows) < 274 or any(t-i*F not in rows for i in range(1, 13)):
        return None
    # Offset the rolling day by the UTC hour so the pinned design gets sin/cos right.
    j = t // H % 24
    a = np.full((feed.N, 7), np.nan)
    for k, row in rows.items():
        a[j*12 + (k - t + DAY)//F] = row[1:8]
    x, scale = forecast.design(a)
    assert np.isfinite(x[j]).all() and np.isfinite(scale[j])
    return x[j], scale[j]


def block(t):
    b = t - t % (4*H)
    return b if BEGIN <= b and b+4*H <= END else None


def gate(t, j, cost, previous):
    b = block(t)
    if b is None:
        return "BOUNDARY"
    for s in range(b, t, H):
        prior = previous.get(s)
        if prior in CHOSEN:
            return "USED"
        if prior != "WAIT":
            return "GAP"
    if j < MODEL["cutoff"][2] and t != b+3*H:
        return "WAIT"
    return "SIGNAL" if j > cost else "ABSTAIN"


def predict(t, vector, previous):
    x, v = vector
    values = forecast.forecast(x[None, :], np.array([v]), PARAMS)[0]
    p, u, d, side, _, _, j, cost = map(float, values)
    return dict(T=t, model=MODEL_HASH, p=p, U=u, D=d, side=int(side), J=j,
                cost=cost, gate=gate(t, j, cost, previous),
                entry=stamp(t+F), close=stamp(t+EXIT))


def activity_ms(event):
    dt = datetime.fromisoformat(event["timestamp"])
    assert dt.tzinfo is not None
    return int(dt.timestamp()*1000)


def timely(t, event, commit):
    return bool(event and event["activity_type"] == "push" and event["ref"] == REF
                and event["after"] == commit and event["id"] and
                t <= activity_ms(event) < t+F)


def prices(t, rows):
    a, b = rows.get(t+F), rows.get(t+EXIT-F)
    if a and b:
        return Decimal(a[1]), Decimal(b[4])


def score(side, pair):
    a, b = pair
    gross = 10000 * side * (b-a)
    net = gross - 7*(a+b)
    return dict(hit=int(gross > 0), win=int(net > 0), flat=int(a == b),
                up=int(b > a), down=int(b < a), bp=float(net/a))


def summarize(t, pred, proof, close, asof):
    row = dict(T=t, utc=stamp(t), state="FUTURE")
    if t > asof:
        return row
    row["state"] = "MISSING" if asof >= t+F else "OPEN"
    if pred is None:
        return row
    assert pred["T"] == t and pred["model"] == MODEL_HASH
    row.update(side=pred["side"], gate=pred["gate"], p=pred["p"])
    if not proof:
        row["state"] = "UNVERIFIED"
        return row
    event = proof["event"]
    row.update(pushed=event["timestamp"], sha=proof["commit"])
    if not timely(t, event, proof["commit"]):
        row["state"] = "LATE"
        return row
    row["state"] = "NO_PRICE" if asof >= t+GRACE else "PENDING"
    if close:
        assert asof >= t+EXIT and close["T"] == t
        pair = prices(t, parse(t, close["request"], closing=True))
        assert pair
        row.update(state="SCORED", entry=str(pair[0]), exit=str(pair[1]),
                   **score(pred["side"], pair))
    return row


def ledger(asof):
    rows = []
    for t in SLOTS:
        root = folder(t)
        parts = [read(root/f) for f in ("forecast.json", "proof.json", "close.json")]
        rows.append(summarize(t, *parts, asof))
    return rows
