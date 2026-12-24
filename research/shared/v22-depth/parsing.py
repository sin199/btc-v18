"""Offline selection of the first eligible OKX response in each fixed window.

T and venue timestamps are UTC milliseconds. Local boundaries use the full
nanosecond request and response timestamps. Attempts are supplied in order.
"""
from hashlib import sha256
import json
from math import fsum, isfinite

API = "https://www.okx.com/api/v5/"
SWAP = "BTC-USDT-SWAP"
INDEX = "BTC-USDT"
NS = 1_000_000
F = 300_000
DAY = 86_400_000
EXIT = 7 * F
PHASES = {"early": (-240_000, -180_000), "late": (-75_000, -15_000)}
PATHS = {
    "book": f"market/books?instId={SWAP}&sz=20",
    "flow": f"market/trades?instId={SWAP}&limit=100",
    "oi": f"public/open-interest?instType=SWAP&instId={SWAP}",
    "index": f"market/index-tickers?instId={INDEX}",
}


def url(t, kind):
    if kind in ("bars", "close"):
        cursor, limit = (t, 288) if kind == "bars" else (t + EXIT, 6)
        return API + f"market/candles?instId={SWAP}&bar=5m&after={cursor}&limit={limit}"
    return API + PATHS[kind]


def _first(requests, target, low, high, parse):
    for req in requests:
        try:
            if req["url"] != target or req["status"] != 200 or req["exit"] != 0:
                continue
            start, end = req["start_ns"], req["end_ns"]
            if (type(start) is not int or type(end) is not int
                    or not low * NS <= start <= end < high * NS):
                continue
            raw = req["body"]
            if not isinstance(raw, str) or sha256(raw.encode()).hexdigest() != req["sha256"]:
                continue
            body = json.loads(raw)
            if body["code"] != "0" or not isinstance(body["data"], list):
                continue
            value = parse(body["data"], end)
            if value is not None:
                return value
        except (KeyError, TypeError, ValueError, IndexError, ArithmeticError, RecursionError):
            # A malformed response is unusable. Never splice attempts together.
            continue
    return None


def _ms(s):
    if not isinstance(s, str) or not s.isascii() or not s.isdecimal() or s.startswith("0"):
        raise ValueError("expected epoch ms")
    return int(s)


def _positive(s):
    if not isinstance(s, str) or "_" in s:
        raise ValueError("expected OKX decimal string")
    x = float(s)
    if not 0 < x or not isfinite(x):
        raise ValueError("expected positive finite value")
    return x


def _side(levels, sign):
    if not isinstance(levels, list) or len(levels) != 20:
        raise ValueError("expected 20 price levels")
    px, sizes = [], []
    for row in levels:
        if not isinstance(row, list):
            raise ValueError("malformed level")
        price, size = _positive(row[0]), _positive(row[1])
        if px and sign * (price - px[-1]) <= 0:
            raise ValueError("duplicate or out-of-order level")
        px.append(price)
        sizes.append(size)
    return px[0], fsum(sizes)


def _book(item):
    bid, left = _side(item["bids"], -1)
    ask, right = _side(item["asks"], 1)
    if bid >= ask or not isfinite(left + right) or not isfinite(bid + ask):
        raise ValueError("crossed or invalid market")
    return (left - right) / (left + right), (bid + ask) / 2


def _flow(data):
    if len(data) != 100:
        raise ValueError("incomplete trades")
    ids, buys, sells = set(), [], []
    for trade in data:
        tid = trade["tradeId"]
        if (trade["instId"] != SWAP or not isinstance(tid, str) or not tid or tid in ids
                or trade["side"] not in ("buy", "sell")):
            raise ValueError("bad trade")
        ids.add(tid)
        _positive(trade["px"])
        (buys if trade["side"] == "buy" else sells).append(_positive(trade["sz"]))
    left, right = fsum(buys), fsum(sells)
    if not isfinite(left + right):
        raise ValueError("invalid total volume")
    return (left - right) / (left + right)


def snapshot(t, phase, requests):
    """Return the required book with separately optional diagnostics."""
    left, right = PHASES[phase]
    low, high = t + left, t + right
    requests = tuple(requests)

    def resolve(kind):
        def parse(data, end):
            # Trades span a variable lookback. Only the newest trade must be fresh.
            newest = max(_ms(item["ts"]) for item in data)
            if (not low <= newest < high
                    or not -1_000 * NS <= end - newest * NS <= 10_000 * NS):
                return None
            if kind == "flow":
                return _flow(data)
            item, = data
            if kind == "book":
                if "instId" in item and item["instId"] != SWAP:
                    return None
                return _book(item)
            if kind == "index" and item["instId"] == INDEX:
                return _positive(item["idxPx"])
            if kind == "oi" and item["instId"] == SWAP:
                return _positive(item["oi"])
            return None
        return _first(requests, url(t, kind), low, high, parse)

    book = resolve("book")
    if book is None:
        return None
    depth, mid = book
    return dict(depth=depth, mid=mid, flow=resolve("flow"), oi=resolve("oi"),
                index=resolve("index"))


def _confirmed(row):
    if len(row) != 9 or row[-1] != "1":
        return False
    try:
        o, h, low, c, _, _, _ = map(_positive, row[1:8])
    except ValueError:
        return False
    return low <= min(o, c) <= max(o, c) <= h


def _candles(data, begin, end):
    seen = {}
    for row in data:
        if not isinstance(row, list):
            raise ValueError("bad candle")
        ts = _ms(row[0])
        if ts in seen or ts % F or not begin <= ts < end:
            raise ValueError("duplicate, misaligned or out-of-window candle")
        seen[ts] = row
    return {ts: row for ts, row in seen.items() if _confirmed(row)}


def bars(t, requests):
    def parse(data, end):
        rows = _candles(data, t - DAY, t)
        if len(rows) >= 274 and all(t - i * F in rows for i in range(1, 13)):
            return rows
        return None
    return _first(requests, url(t, "bars"), t, t + 180_000, parse)


def prices(t, requests):
    def parse(data, end):
        rows = _candles(data, t + F, t + EXIT)
        return rows[t + F][1], rows[t + EXIT - F][4]
    return _first(requests, url(t, "close"), t + EXIT, t + EXIT + DAY, parse)
