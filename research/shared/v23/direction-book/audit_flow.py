"""Recalculate a saved prospective microstructure decision from its raw public frames.

This standalone verifier reads neither the producer nor later outcome prices. It
uses exact Decimal book and volume values, and compares each recorded bucket,
pair, control and call. Usage: python -B audit_flow.py LEDGER [BAR ...].
"""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import gzip
import json
import math
from pathlib import Path
from statistics import median

INSTRUMENT = "BTC-USDT-SWAP"
D = Decimal
RESPONSE_EPS = D("0.00000001")


class NoData(ValueError):
    """The raw stream cannot support a price-response forecast."""


def require(statement, reason):
    if not statement:
        raise NoData(reason)


def write_digest(raw):
    return sha256(raw).hexdigest()


def load_json(path):
    raw = path.read_bytes()
    content = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
    return write_digest(raw), json.loads(content, parse_float=D)


def frames(source, name):
    require(not source["failures"], "capture reported dropped evidence")
    old_mono = -1
    old_received = -1
    old_t = -1
    for received, mono, message in source["packets"][name]:
        require(
            type(received) is int and source["begin"] <= received <= source["end"]
            and type(mono) is int and mono >= old_mono and received >= old_received - 200,
            "receive clock mismatch",
        )
        old_mono, old_received = mono, received
        if "event" in message:
            require(message["event"] != "error", "subscription failed")
            continue
        require(message["arg"] == dict(channel=name, instId=INSTRUMENT), "channel or symbol mismatch")
        require(len(message["data"]) == 1, "invalid frame row count")
        obj = message["data"][0]
        t = int(obj["ts"])
        require(0 < t <= received + 2000 and t >= old_t, "exchange clock mismatch")
        old_t = t
        yield t, message.get("action"), obj


def book_frames(source):
    bid, ask = {}, {}
    previous = None
    for t, action, row in frames(source, "books"):
        seq, prev = int(row["seqId"]), int(row["prevSeqId"])
        if previous is None:
            require(action == "snapshot" and prev == -1, "book does not start from a snapshot")
        else:
            require(action == "update" and seq >= prev and prev == previous, "book chain interrupted")
            if seq == prev:
                require(not (row["bids"] or row["asks"]), "heartbeat changes depth")
        previous = seq
        for side, name in [(bid, "bids"), (ask, "asks")]:
            rep = set()
            for depth in row[name]:
                price, size = map(D, depth[:2])
                require(price.is_finite() and size.is_finite() and price > 0 and size >= 0 and price not in rep,
                        "bad or duplicate book price")
                rep.add(price)
                if size > 0:
                    side[price] = size
                elif price in side:
                    del side[price]
        require(bid and ask and max(bid) < min(ask), "bad top of book")
        yield t, seq, max(bid), min(ask)


def trade_frames(source):
    previous = None
    for t, _, row in frames(source, "trades-all"):
        id_ = int(row["tradeId"])
        size = D(row["sz"])
        px = D(row["px"])
        require(row["instId"] == INSTRUMENT and row["side"] in ("buy", "sell"), "unexpected trade")
        require(size.is_finite() and px.is_finite() and size > 0 and px > 0, "bad trade values")
        require(id_ > 0 and (previous is None or id_ == previous + 1), "trade ID discontinuity")
        previous = id_
        yield t, id_, 1 if row["side"] == "buy" else -1, size, row.get("source")


def get_mid(available, t):
    for stamp, seq, bid, ask in reversed(available):
        if stamp < t:
            break
    else:
        return None, "no_book"
    if t - stamp > 2000:
        return None, "stale_book"
    mid = (ask + bid) / 2
    spread = (ask - bid) / mid * 10000
    if spread > D(2) + RESPONSE_EPS:
        return None, "wide_spread"
    return dict(t=stamp, seq=seq, mid=mid, spread_bp=spread), None


def bp(a, b):
    return (b["mid"] - a["mid"]) * 10000 / a["mid"]


def signed(x):
    return int(x > 0) - int(x < 0)


def selection(half, miss, missing_reason):
    if None in half:
        return miss, missing_reason
    if any(abs(x) + RESPONSE_EPS < D("0.05") for x in half):
        return 0, "weak_response"
    first, second = map(signed, half)
    return (first, "agreed") if first == second else (0, "inconsistent_halves")


def pair_events(candidates):
    by_time = {event["t"]: event for event in candidates if event["response_bp"] is not None}
    calendar = list(sorted(by_time))
    eligible = []
    for row_num, start in enumerate(calendar):
        for stop in calendar[row_num + 1:]:
            a, b = by_time[start], by_time[stop]
            if a["side"] != b["side"]:
                va, vb = sorted((a["size"], b["size"]))
                ratio = Fraction(vb) / Fraction(va)
                if ratio <= 2:
                    eligible.append((ratio, start, stop))
    occupied, matched = set(), []
    for ratio, first, second in sorted(eligible):
        if {first, second} & occupied:
            continue
        occupied |= {first, second}
        a, b = by_time[first], by_time[second]
        buy, sell = (a, b) if a["side"] > 0 else (b, a)
        effect = (a["response_bp"] + b["response_bp"]) / 2
        matched.append(dict(buy_t=buy["t"], sell_t=sell["t"], size_ratio=ratio,
                            response_bp=effect, clipped_bp=max(D(-5), min(D(5), effect))))
    return matched


def score_source(source):
    bar = source["bar"]
    start = bar - 120000
    book_full = list(book_frames(source))
    tape_full = list(trade_frames(source))
    before, tape = [[row for row in x if row[0] < bar] for x in (book_full, tape_full)]
    for prior, full in zip((before, tape), (book_full, tape_full)):
        require(prior and prior[0][0] < start and prior[-1][0] >= bar - 2000 and full[-1][0] >= bar,
                "missing exchange-time coverage before the decision boundary")
    # Match the producer's declared windows. The last available price after an
    # equal exchange timestamp wins within its verified book sequence.
    book = [row for row in before if row[0] >= start - 2000]
    trades = [row for row in tape if row[0] >= start]
    by_slot = defaultdict(list)
    for t, id_, side, size, _ in trades:
        dist = t - start
        if dist % 4000 < 1000:
            by_slot[start + (dist // 4000) * 4000].append((id_, side, size))

    halves = []
    for half in (start, start + 60000):
        events, price_only = [], []
        event_counts = Counter()
        book_counts = Counter()
        for t in range(half, half + 60000, 4000):
            a, error_a = get_mid(book, t + 1000)
            b, error_b = get_mid(book, t + 3000)
            error = error_a or error_b
            response = None
            if error:
                book_counts[error] += 1
            else:
                response = bp(a, b)
                price_only.append(dict(t=t, origin=a, end=b, response_bp=response))

            prints = by_slot[t]
            if not prints:
                event_counts["no_trade"] += 1
                continue
            buys = sum((size for _, side, size in prints if side == 1), D(0))
            sells = sum((size for _, side, size in prints if side == -1), D(0))
            if 4 * abs(buys - sells) < buys + sells:
                event_counts["no_shock"] += 1
                continue
            event_counts[error or "usable"] += 1
            events.append(dict(
                t=t, size=buys + sells, side=signed(buys - sells), flow=(buys - sells)/(buys + sells),
                first_trade=prints[0][0], last_trade=prints[-1][0], trades=len(prints),
                origin=a, end=b, reason=error, response_bp=response,
            ))
        pairs = pair_events(events)
        halves.append(dict(
            start=half, end=half + 60000, buckets=15, counts=dict(event_counts),
            shocks=events, pairs=pairs,
            score_bp=median([x["clipped_bp"] for x in pairs]) if len(pairs) >= 2 else None,
            price_only=dict(samples=price_only, omissions=dict(book_counts),
                            score_bp=median([x["response_bp"] for x in price_only]) if len(price_only) >= 2 else None),
        ))

    call, reason = selection([half["score_bp"] for half in halves], 0, "insufficient_pairs")
    passive, passive_reason = selection([h["price_only"]["score_bp"] for h in halves],
                                        None, "insufficient_books")
    signed_volume = sum((r[2] * r[3] for r in trades), D(0))
    size = sum((r[3] for r in trades), D(0))
    begin, _ = get_mid(book, start)
    end, _ = get_mid(book, bar)
    trend = bp(begin, end) if begin and end else None
    return dict(bar=bar, direction=call, reason=reason, halves=halves, controls=dict(
        price_only=passive, price_only_reason=passive_reason,
        flow=signed(signed_volume) if size else None, flow_imbalance=signed_volume/size if size else None,
        trend=signed(trend) if trend is not None else None, trend_bp=trend,
        trade_count=len(trades), trade_volume=size, trend_origin=begin, trend_latest=end,
    ), input=dict(
        books=len(before), trades=len(tape), firstBook=before[0][0], lastBook=before[-1][0],
        firstTradeId=tape[0][1], lastTradeId=tape[-1][1],
        enhancedLiquidityPrints=sum(t[4] == "1" for t in trades),
    ))


def compare(want, saved, key="candidate"):
    if isinstance(want, dict):
        if not isinstance(saved, dict) or want.keys() != saved.keys():
            raise ValueError(f"{key}: fields differ")
        for column, val in want.items():
            compare(val, saved[column], key + "." + column)
    elif isinstance(want, list):
        if not isinstance(saved, list) or len(want) != len(saved):
            raise ValueError(f"{key}: lengths differ")
        for i, (a, b) in enumerate(zip(want, saved)):
            compare(a, b, f"{key}[{i}]")
    elif isinstance(want, (Decimal, Fraction)):
        if not isinstance(saved, (Decimal, int, float)) or not math.isclose(float(want), float(saved),
                                                                             rel_tol=1e-11, abs_tol=1e-8):
            raise ValueError(f"{key}: {saved!r} differs from independently derived {want!r}")
    elif want != saved:
        raise ValueError(f"{key}: {saved!r} differs from independently derived {want!r}")


def verify(folder, bar):
    issue_sha, issue = load_json(folder / "issues" / f"{bar}.json")
    _, receipt = load_json(folder / "receipts" / f"{bar}.json")
    stream_sha, source = load_json(folder / "streams" / f"{bar}.json.gz")
    if issue_sha != receipt["issueSha256"] or stream_sha != issue["streamSha256"]:
        raise ValueError(f"{bar}: source or issued file hash")
    issue_at = issue["issueAt"]
    if not (issue["bar"] == receipt["bar"] == source["bar"] == bar and
            issue["symbol"] == INSTRUMENT and source["end"] == issue["sourceEnd"] and
            source["end"] <= issue["deviceIssueMs"] <= receipt["deviceSavedMs"] < bar + 90000 and
            bar <= issue_at <= receipt["savedExchangeMs"] < bar + 90000 and receipt["valid"] is True):
        raise ValueError(f"{bar}: invalid recorded receipt times")
    if receipt["savedExchangeMs"] - issue_at != receipt["deviceSavedMs"] - issue["deviceIssueMs"]:
        raise ValueError(f"{bar}: inconsistent calibrated duration")
    original = issue["candidate"]
    try:
        calculated = score_source(source)
    except NoData as error:
        if original["reason"] != "incomplete_source" or original["direction"] is not None:
            raise ValueError(f"{bar}: claimed complete inputs did not verify: {error}") from error
        if any(original["controls"].get(name) is not None for name in ("flow", "trend", "price_only")):
            raise ValueError(f"{bar}: unexpected controls with missing source")
        return dict(bar=bar, stream=stream_sha, issue=issue_sha, verified="missing_source")
    compare(calculated, original)
    return dict(bar=bar, stream=stream_sha, issue=issue_sha, verified="candidate",
                direction=original["direction"], reason=original["reason"],
                quantity=original["input"]["trades"], books=original["input"]["books"],
                pairs=[len(r["pairs"]) for r in original["halves"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("bar", type=int, nargs="*")
    args = parser.parse_args()
    bars = args.bar or [int(f.stem) for f in sorted((args.ledger / "issues").glob("*.json"))]
    if not bars:
        raise SystemExit("No saved decisions to verify")
    for bar in bars:
        print(json.dumps(verify(args.ledger, bar), ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
