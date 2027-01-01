"""Compare midpoint responses to similar-sized buy and sell shocks before a bar.

The caller supplies validated same-instrument streams received by its cutoff.
It owns connection epochs, order book chain checks and receive-time coverage.
This module uses only rows timestamped strictly before the decision bar.
"""
from bisect import bisect_left
from collections import Counter
from decimal import Decimal
from math import isfinite
from statistics import median

WINDOW_MS = 60000
BUCKET_MS = 4000
FLOW_MS = 1000
RESPONSE_MS = 3000
MAX_BOOK_AGE_MS = 2000
MAX_SPREAD_BP = 2.0
MIN_FLOW_IMBALANCE = Decimal("0.25")
MAX_VOLUME_RATIO = Decimal(2)
MIN_PAIRS_PER_WINDOW = 2
RESPONSE_CAP_BP = 5.0
REQUIRED_RESPONSE_BP = 0.05
EPS_BP = 1e-8


def _positive_number(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _int(value):
    return type(value) is int and value >= 0


def _sign(value):
    return (value > 0) - (value < 0)


def _known_before(rows, before, first):
    chosen = []
    previous = None
    for row in rows:
        timestamp = row["t"]
        if not _int(timestamp):
            raise ValueError("invalid exchange timestamp")
        if timestamp >= before or timestamp < first:
            continue
        if previous is not None and timestamp < previous:
            raise ValueError("exchange time moved backward")
        chosen.append(row)
        previous = timestamp
    return chosen


def _checked_books(book_rows):
    for row in book_rows:
        if not _int(row["seq"]):
            raise ValueError("invalid book sequence")
        if not _positive_number(row["bid"]) or not _positive_number(row["ask"]):
            raise ValueError("invalid best bid or ask")
        if row["bid"] > row["ask"]:
            raise ValueError("crossed book")
    return [row["t"] for row in book_rows]


def _checked_trades(trade_rows):
    last_id = None
    for row in trade_rows:
        trade_id = row["id"]
        if not _int(trade_id) or (last_id is not None and trade_id != last_id + 1):
            raise ValueError("nonconsecutive raw trade IDs")
        if type(row["side"]) is not int or row["side"] not in (-1, 1):
            raise ValueError("unknown taker side")
        if not _positive_number(row["size"]) or not _positive_number(row["price"]):
            raise ValueError("invalid trade size or price")
        last_id = trade_id
    return [row["t"] for row in trade_rows]


def _quote_at(target, rows, times):
    index = bisect_left(times, target) - 1
    if index < 0:
        return None, "no_book"
    row = rows[index]
    if target - row["t"] > MAX_BOOK_AGE_MS:
        return None, "stale_book"
    mid = (row["bid"] + row["ask"]) / 2
    spread_bp = 10000 * (row["ask"] - row["bid"]) / mid
    if spread_bp > MAX_SPREAD_BP + EPS_BP:
        return None, "wide_spread"
    return {"t": row["t"], "seq": row["seq"], "mid": mid, "spread_bp": spread_bp}, None


def _change_bp(origin, end):
    return 10000 * (end["mid"] / origin["mid"] - 1)


def _volume(trades):
    sizes = [(Decimal(str(trade["size"])), trade["side"]) for trade in trades]
    signed = sum((amount * side for amount, side in sizes), Decimal(0))
    volume = sum((amount for amount, _ in sizes), Decimal(0))
    return signed, volume


def _bucket(start, origin, end, error, trades, trade_times):
    a = bisect_left(trade_times, start)
    b = bisect_left(trade_times, start + FLOW_MS, lo=a)
    if a == b:
        return None, "no_trade"
    signed, size = _volume(trades[a:b])
    if abs(signed) < size * MIN_FLOW_IMBALANCE:
        return None, "no_shock"
    event = {
        "t": start, "side": _sign(signed), "size": float(size),
        "_size": size, "flow": float(signed / size),
        "first_trade": trades[a]["id"], "last_trade": trades[b - 1]["id"],
        "trades": b - a,
    }
    event.update(origin=origin, end=end, reason=error, response_bp=None)
    if error:
        return event, error
    event["response_bp"] = _change_bp(origin, end)
    return event, "usable"


def _pairs(shocks):
    """Greedily match comparable sizes in a direction-symmetric order."""
    edges = []
    buys = [s for s in shocks if s["side"] == 1 and s["reason"] is None]
    sells = [s for s in shocks if s["side"] == -1 and s["reason"] is None]
    for buy in buys:
        for sell in sells:
            buy_size = buy["_size"]
            sell_size = sell["_size"]
            larger = max(buy_size, sell_size)
            smaller = min(buy_size, sell_size)
            if larger <= smaller * MAX_VOLUME_RATIO:
                ratio = larger / smaller
                earlier = min(buy["t"], sell["t"])
                later = max(buy["t"], sell["t"])
                # Ratio is monotonically related to the absolute log size difference.
                edges.append((ratio, earlier, later, buy, sell))
    used = set()
    pairs = []
    for ratio, earlier, later, buy, sell in sorted(edges, key=lambda item: item[:3]):
        if earlier in used or later in used:
            continue
        used.update((earlier, later))
        response = (buy["response_bp"] + sell["response_bp"]) / 2
        pairs.append({
            "buy_t": buy["t"], "sell_t": sell["t"], "size_ratio": float(ratio),
            "response_bp": response, "clipped_bp": max(-RESPONSE_CAP_BP, min(RESPONSE_CAP_BP, response)),
        })
    return pairs


def _half(start, books, book_times, trades, trade_times):
    counts = Counter()
    shocks = []
    passive = []
    price_errors = Counter()
    for t in range(start, start + WINDOW_MS, BUCKET_MS):
        origin, error_origin = _quote_at(t + FLOW_MS, books, book_times)
        end, error_end = _quote_at(t + RESPONSE_MS, books, book_times)
        error = error_origin or error_end
        if error is not None:
            price_errors[error] += 1
        else:
            passive.append({"t": t, "origin": origin, "end": end,
                            "response_bp": _change_bp(origin, end)})
        event, state = _bucket(t, origin, end, error, trades, trade_times)
        counts[state] += 1
        if event is not None:
            shocks.append(event)
    pairs = _pairs(shocks)
    for shock in shocks:
        del shock["_size"]
    score = median([pair["clipped_bp"] for pair in pairs]) if len(pairs) >= MIN_PAIRS_PER_WINDOW else None
    return {
        "start": start, "end": start + WINDOW_MS, "buckets": WINDOW_MS // BUCKET_MS,
        "counts": dict(counts), "shocks": shocks, "pairs": pairs, "score_bp": score,
        "price_only": {
            "samples": passive, "omissions": dict(price_errors),
            "score_bp": median([item["response_bp"] for item in passive]) if len(passive) >= 2 else None,
        },
    }


def _reduce(a, b, *, missing, missing_reason):
    if a is None or b is None:
        return missing, missing_reason
    if min(abs(a), abs(b)) + EPS_BP < REQUIRED_RESPONSE_BP:
        return 0, "weak_response"
    if _sign(a) != _sign(b):
        return 0, "inconsistent_halves"
    return _sign(a), "agreed"


def decide(bar_ms, books, trades):
    """Return a direction, matched response evidence, and two simple controls."""
    if not _int(bar_ms) or bar_ms <= 2 * WINDOW_MS + MAX_BOOK_AGE_MS:
        raise ValueError("invalid decision bar")
    first = bar_ms - 2 * WINDOW_MS
    books = _known_before(books, bar_ms, first - MAX_BOOK_AGE_MS)
    trades = _known_before(trades, bar_ms, first)
    book_times = _checked_books(books)
    trade_times = _checked_trades(trades)

    halves = [_half(start, books, book_times, trades, trade_times)
              for start in (first, first + WINDOW_MS)]
    side, reason = _reduce(*(half["score_bp"] for half in halves),
                           missing=0, missing_reason="insufficient_pairs")
    price_only, price_reason = _reduce(*(half["price_only"]["score_bp"] for half in halves),
                                       missing=None, missing_reason="insufficient_books")
    signed, size = _volume(trades)
    origin, _ = _quote_at(first, books, book_times)
    latest, _ = _quote_at(bar_ms, books, book_times)
    trend_bp = _change_bp(origin, latest) if origin is not None and latest is not None else None
    return {
        "bar": bar_ms, "direction": side, "reason": reason, "halves": halves,
        "controls": {
            "flow": _sign(signed) if size else None, "flow_imbalance": float(signed / size) if size else None,
            "trend": _sign(trend_bp) if trend_bp is not None else None, "trend_bp": trend_bp,
            "price_only": price_only, "price_only_reason": price_reason,
            "trade_count": len(trades), "trade_volume": float(size),
            "trend_origin": origin, "trend_latest": latest,
        },
    }
