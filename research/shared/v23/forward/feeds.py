"""Public BTC perpetual feeds. UTC milliseconds, closed bars and real trades only."""
import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd

BASE = {"bn": "https://fapi.binance.com/fapi/", "okx": "https://www.okx.com/api/v5/"}
SYMBOL = {"bn": "BTCUSDT", "okx": "BTC-USDT-SWAP"}
STEP, COUNT = 300_000, 289
WINDOW, QUOTE_AGE = 15_000, 5_000


class FeedError(RuntimeError):
    """Reject an unverified response. Never switch venue or replay a cached price."""


def _now():
    return time.time_ns() // 1_000_000


def _require(ok, why):
    if not ok:
        raise FeedError(why)


def _positive(value):
    try:
        x = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise FeedError("invalid numeric field") from exc
    _require(not isinstance(value, bool) and math.isfinite(x) and x > 0, "invalid price/size")
    return x


def _integer(value):
    s = str(value)
    _require(s.isascii() and s.isdigit() and len(s) <= 19 and int(s) > 0, "invalid timestamp/id")
    return int(s)


def _fetch(venue, path, **params):
    _require(venue in BASE, "unknown venue")
    url = BASE[venue] + path + ("?" + urlencode(params) if params else "")
    req = Request(url, headers={"User-Agent": "BTC-V23-Research/1.0", "Cache-Control": "no-cache"})
    try:
        with urlopen(req, timeout=7) as response:
            _require(response.geturl() == url and response.status == 200, f"{venue}: unexpected endpoint")
            raw = response.read()
            received = _now()
        payload = json.loads(raw)
    except HTTPError as exc:
        raise FeedError(f"{venue} {path}: HTTP {exc.code}") from exc
    except (URLError, OSError, ValueError) as exc:
        raise FeedError(f"{venue} {path}: {exc}") from exc
    if venue == "okx":
        _require(isinstance(payload, dict) and payload.get("code") == "0"
                 and isinstance(payload.get("data"), list), f"okx {path}: invalid response")
        payload = payload["data"]
    elif isinstance(payload, dict) and "code" in payload:
        raise FeedError(f"bn {path}: code {payload['code']}")
    return payload, received


def _one(rows):
    _require(isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict),
             "expected exactly one record")
    return rows[0]


def _clock(venue):
    start = _now()
    if venue == "okx":
        data, received = _fetch(venue, "public/time")
        stamp = _integer(_one(data).get("ts"))
    else:
        data, received = _fetch(venue, "v1/time")
        _require(isinstance(data, dict), "invalid Binance time")
        stamp = _integer(data.get("serverTime"))
    _require(0 <= received-start <= 5_000 and start-2_000 <= stamp <= received+2_000,
             f"{venue}: unreliable exchange clock")
    return stamp


def load_bars(venue):
    """Last 289 closed candles in increasing time order. Prices in USDT, volume in BTC."""
    end = _clock(venue) // STEP * STEP
    if venue == "okx":
        data, received = _fetch(venue, "market/candles", instId=SYMBOL[venue], bar="5m", limit=300)
    else:
        data, received = _fetch(venue, "v1/klines", symbol=SYMBOL[venue], interval="5m", limit=300)
    _require(isinstance(data, list) and end <= received < end+STEP, f"{venue}: rollover or stale data")
    rows = {}
    for bar in data:
        _require(isinstance(bar, list) and len(bar) >= (9 if venue == "okx" else 8),
                 "malformed candle")
        t = _integer(bar[0]) + STEP
        _require(t % STEP == 0 and t <= end+STEP, "misaligned or future candle")
        if not end-COUNT*STEP < t <= end:
            continue
        _require(t not in rows, "duplicate candle")
        if venue == "okx":
            _require(bar[8] == "1", "unconfirmed OKX candle")
        else:
            _require(_integer(bar[6]) == t-1, "invalid Binance close time")
        o,h,l,c = map(_positive, bar[1:5])
        volume = _positive(bar[6 if venue == "okx" else 5])
        vwap = _positive(bar[7]) / volume
        _require(l <= min(o,c) <= max(o,c) <= h and l-.01 <= vwap <= h+.01,
                 "invalid OHLC or volume")
        rows[t] = (t,o,h,l,c,volume)
    _require(len(rows) == COUNT, f"{venue}: missing closed candles")
    return pd.DataFrame([rows[t] for t in sorted(rows)],
                        columns=["t","open","high","low","close","volume"])


def _trade(venue, item):
    _require(isinstance(item, dict), "invalid trade")
    if venue == "okx":
        _require(item.get("instId") == SYMBOL[venue], "wrong OKX instrument")
        _positive(item.get("sz"))
        return _integer(item.get("tradeId")), _integer(item.get("ts")), _positive(item.get("px"))
    # Binance recent trades are scoped by the symbol in the exact request URL.
    _require(item.get("symbol", SYMBOL[venue]) == SYMBOL[venue], "wrong Binance symbol")
    _positive(item.get("qty"))
    return _integer(item.get("id")), _integer(item.get("time")), _positive(item.get("price"))


def quote(venue):
    """Latest actual trade. Reject stale records regardless of HTTP response time."""
    _require(venue in BASE, "unknown venue")
    if venue == "okx":
        data, received = _fetch(venue, "market/trades", instId=SYMBOL[venue], limit=1)
    else:
        data, received = _fetch(venue, "v1/trades", symbol=SYMBOL[venue], limit=1)
    _, t, price = _trade(venue, _one(data))
    _require(0 <= received-t <= QUOTE_AGE, f"{venue}: stale or future trade")
    return dict(t=t, price=price, received=received)


def settlement(venue, due_ms):
    """First trade at or after due, confirmed by its immediately preceding real trade.

    None means no verified adjacent pair. Binance only exposes the latest 1,000 raw
    trades publicly. Aggregated trades and candles are never used as substitutes.
    """
    _require(venue in BASE, "unknown venue")
    due = _integer(due_ms)
    if _now() < due:
        return None
    if venue == "okx":
        # OKX 'after' returns older trades. First anchor by timestamp, then request
        # the two trades just below predecessor_id + 2, even hours after expiry.
        path = "market/history-trades"
        prior, _ = _fetch(venue, path, instId=SYMBOL[venue], type=2, after=due, limit=1)
        if not prior:
            return None
        anchor = _trade(venue, _one(prior))
        if anchor[1] >= due:
            return None
        data, received = _fetch(venue, path, instId=SYMBOL[venue], type=1, after=anchor[0]+2, limit=2)
    else:
        anchor = None
        data, received = _fetch(venue, "v1/trades", symbol=SYMBOL[venue], limit=1000)
    _require(isinstance(data, list), "invalid trade page")
    trades = sorted(_trade(venue, item) for item in data)
    if any(x[0] >= y[0] or x[1] > y[1] for x,y in zip(trades, trades[1:])):
        return None
    for prev, cur in zip(trades, trades[1:]):
        if prev[1] < due <= cur[1] <= min(received, due+WINDOW):
            if cur[0] == prev[0]+1 and (anchor is None or prev == anchor):
                return dict(t=cur[1], price=cur[2], received=received,
                            trade_id=cur[0], previous_trade_id=prev[0], previous_t=prev[1])
    return None
