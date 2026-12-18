"""Offline evidence audit. Uses the standard library, no collector or RR-01 imports."""
import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
STEP = 300_000
LIMIT = 60_000
VENUES = ("bn", "okx")
INTERVALS = (1_000, 8_000, 22_000, 42_000)
MODES = {"clean": 0, "after_first": 61, "before_second": 62}
ENDPOINTS = {
    "bn": ("fapi.binance.com/fapi/v1/", {
        "clock": "time", "swap": "klines", "index": "indexPriceKlines", "mark": "markPriceKlines"}),
    "okx": ("www.okx.com/api/v5/", {
        "clock": "public/time", "swap": "market/candles", "index": "market/index-candles",
        "mark": "market/mark-price-candles"}),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def utc(stamp):
    return datetime.fromtimestamp(stamp / 1000, timezone.utc).isoformat(timespec="seconds")


def checksum(obj):
    body = json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return sha256((body + "\n").encode()).hexdigest()


def validate_url(url, venue, name, close):
    prefix, routes = ENDPOINTS[venue]
    address = urlsplit(url)
    require(address.scheme == "https" and address.netloc + address.path == prefix + routes[name],
            "unexpected endpoint")
    expected = {}
    if name != "clock":
        if venue == "bn":
            expected = dict(interval="5m", startTime=str(close - STEP), endTime=str(close - 1), limit="1")
            expected["pair" if name == "index" else "symbol"] = "BTCUSDT"
        else:
            expected = dict(instId="BTC-USDT" if name == "index" else "BTC-USDT-SWAP",
                            bar="5m", after=str(close), limit="2")
    require(sorted(parse_qsl(address.query, keep_blank_values=True)) == sorted(expected.items()),
            "instrument or time range mismatch")


def check_packet(packet, venue, name, close, offset, snapshot_ms):
    validate_url(packet["url"], venue, name, close)
    start, finish = packet["sent_ms"], packet["received_ms"]
    require(close + offset <= start <= finish <= snapshot_ms, "request or snapshot timing")
    elapsed = packet["elapsed_us"]
    require(elapsed >= 0 and abs(elapsed / 1_000 - (finish - start)) <= 5, "wall / monotonic drift")
    skew = final = None
    if "raw" in packet:
        raw = packet["raw"].encode()
        require(packet["http"] == 200 and packet["curl_exit"] == 0, "unexpected success body")
        require(sha256(raw).hexdigest() == packet["sha256"] and len(raw) == packet["size"],
                "public body integrity")
        body = json.loads(raw)
        if venue == "bn" or body.get("code") == "0":
            if name == "clock":
                server = int(body["serverTime"] if venue == "bn" else body["data"][0]["ts"])
                skew = server - (start + finish) / 2
            else:
                rows = body if venue == "bn" else body["data"]
                matches = [r for r in rows if int(r[0]) == close - STEP]
                if len(matches) == 1:
                    candle = matches[0]
                    final = int(candle[6]) == close - 1 if venue == "bn" else str(candle[-1]) == "1"
    return dict(close_utc=utc(close), venue=venue, offset_ms=offset, endpoint=name,
                http=packet["http"], curl_exit=packet["curl_exit"], sent_lag_ms=start - close,
                receive_lag_ms=finish - close, elapsed_us=elapsed, bytes=packet["size"],
                clock_skew_ms=skew, target_close_field_ok=final,
                body_retained="raw" in packet, sha256=packet["sha256"])


def decode(venue, close, packets):
    # Reconstruct eligibility and the target bar directly from public JSON.
    if any("raw" not in part for part in packets.values()):
        return None
    available = max(p["received_ms"] for p in packets.values())
    if available > close + LIMIT:
        return None
    bodies = {key: json.loads(p["raw"]) for key, p in packets.items()}
    if venue == "okx" and any(b.get("code") != "0" for b in bodies.values()):
        return None
    clock = packets["clock"]
    server = int(bodies["clock"]["serverTime"] if venue == "bn" else bodies["clock"]["data"][0]["ts"])
    skew = server - (clock["sent_ms"] + clock["received_ms"]) / 2
    if (server < close or abs(skew) > 5000 or clock["elapsed_us"] > 6_000_000 or
            clock["received_ms"] - clock["sent_ms"] > 6000):
        return None
    sources = {}
    for key in ("swap", "index", "mark"):
        rows = bodies[key] if venue == "bn" else bodies[key]["data"]
        if any(int(x[0]) % STEP for x in rows):
            return None
        target = [x for x in rows if int(x[0]) == close - STEP and
                  (int(x[6]) == close - 1 if venue == "bn" else str(x[-1]) == "1")]
        if len(target) != 1:
            return None
        sources[key] = target[0]
    swap = sources["swap"]
    o, h, l, c = map(float, swap[1:5])
    v, q = float(swap[5 if venue == "bn" else 6]), float(swap[7])
    index, mark = float(sources["index"][4]), float(sources["mark"][4])
    buy = float(swap[9]) if venue == "bn" else None
    if not all(math.isfinite(value) and value > 0 for value in (o, h, l, c, v, q, index, mark)):
        return None
    if not (l <= o <= h and l <= c <= h and l - .01 <= q / v <= h + .01):
        return None
    if max(abs(c / index - 1), abs(c / mark - 1)) >= .05 or (buy is not None and not 0 <= buy <= v):
        return None
    return dict(venue=venue, t=close - STEP, o=o, h=h, l=l, c=c, v=v, q=q, index=index, mark=mark,
                buy=buy, available_ms=available, kind="observed", source_sha=checksum(packets))


def market_evidence(bundle, close, venue, blocked_until, requests):
    snapshot = bundle["snapshot.json"]
    hashes = []
    bar = None
    last_reason = "held"
    expected_files = set()
    for offset in INTERVALS:
        if bar or close + offset < blocked_until:
            continue
        filename = f"{venue}-{offset}.json"
        expected_files.add(filename)
        attempt = bundle[filename]
        require(attempt["offset_ms"] == offset, "incorrect probe offset")
        parts = attempt["packets"]
        require(set(parts) == set(ENDPOINTS[venue][1]), "endpoint coverage")
        for key, packet in parts.items():
            requests.append(check_packet(packet, venue, key, close, offset, snapshot["created_ms"]))
            blocked_until = max(blocked_until, packet.get("retry_ms", 0))
            if packet["http"] == 451:
                blocked_until = max(blocked_until, close + LIMIT)
        hashes.append(checksum(attempt))
        bar = decode(venue, close, parts)
        last_reason = attempt["status"]
        require((last_reason == "ready") == bool(bar), "bar selection disagreement")
    require(expected_files == {f for f in bundle if f.startswith(venue + "-")}, "extra attempts")
    expected = dict(status="ready" if bar else "missing", bar=bar, attempts=hashes)
    require(snapshot["markets"][venue] == expected, "reconstructed input differs")
    lag = bar["available_ms"] - close if bar else None
    result = dict(close_utc=utc(close), venue=venue, attempts=len(hashes), status=expected["status"],
                  last_reason=last_reason, arrival_ms=lag, pair_arrival_ms=None)
    return result, blocked_until


def inspect_path(bundle, close, mode):
    snapshot = bundle["snapshot.json"]
    order = snapshot["order"]
    events = bundle[f"{mode}.log.json"]
    exits = [MODES[mode], 0] if mode == "clean" else [MODES[mode], 0, 0]
    require([e["exit"] for e in events] == exits, "fault execution or repeat mismatch")
    expected_names = {f"{k}.json" for k in VENUES}
    first_names = expected_names if mode == "clean" else {order[0] + ".json"}
    require(set(events[0]["files"]) == first_names, "unexpected first publication")
    require(set(events[-2]["files"]) == expected_names, "incomplete publication before repeat")
    require(events[0]["staged"] == int(mode == "before_second"), "wrong interruption phase")
    staged = [value for key, value in bundle.items() if key.startswith(mode + "/.rr-01-")]
    require(len(staged) == int(mode == "before_second"), "unexpected temporary files")
    if staged:
        second = order[1]
        require(staged[0]["venue"] == second and staged[0]["close_ms"] == close and
                staged[0]["input"] == snapshot["markets"][second], "incorrect staged data")
    require(set(events[-1]["files"]) == expected_names and events[-2]["files"] == events[-1]["files"],
            "repeat changed official set")
    actual_names = {key.split("/", 1)[1] for key in bundle
                    if key.startswith(mode + "/") and key.endswith(".json")}
    require(actual_names == expected_names, "extra or missing official document")
    previous = snapshot["created_ms"]
    for action in events:
        require(previous <= action["start_ms"] <= action["end_ms"], "attempt time order")
        previous = action["end_ms"]
    records = []
    for i, k in enumerate(order):
        filename = k + ".json"
        receipt = bundle[f"{mode}/{filename}"]
        proof = bundle[f"{mode}/{k}.proof"]
        receipt_hash = checksum(receipt)
        require(proof["sha256"] == receipt_hash, "receipt checksum")
        recovered = i == 1 and mode != "clean"
        action = events[int(recovered)]
        for event in events[int(recovered):]:
            require(event["files"][filename] == receipt_hash, "existing bytes changed")
        require((receipt["kind"], receipt["venue"], receipt["close_ms"]) == ("RR-02-shadow", k, close),
                "receipt identity")
        require(receipt["input"] == snapshot["markets"][k], "snapshot mismatch")
        done = proof["completed_ms"]
        require(close <= action["start_ms"] <= receipt["asof_ms"] <= receipt["recorded_ms"] <= done
                <= action["end_ms"], "invalid publication sequence")
        records.append(dict(close_utc=utc(close), mode=mode, venue=k, status=receipt["input"]["status"],
                            recovered=recovered, completed_lag_ms=done - close,
                            recovery_ms=done - events[0]["end_ms"] if recovered else None,
                            spare_ms=close + LIMIT - done, sha256=receipt_hash))
    return records


def audit(evidence):
    manifest = json.loads((evidence / "run.json").read_bytes())
    require(manifest["plan"] == "9e2fed865d77f1983af8eddca19b08b18d46a71b", "unrecognized plan")
    require(manifest["rr01"] == "ea89f497aa5425110ee7dbbba5403d62f9a3c082c55512ee0e5f1c324155abc3",
            "unrecognized RR-01 source")
    for name in ("market.py", "observe.py", "plan.md"):
        require(manifest["sources"][name] == sha256((HERE / name).read_bytes()).hexdigest(),
                f"changed source {name}")
    start = manifest["started_ms"]
    first = math.ceil((start + 15_000) / STEP) * STEP
    require(manifest["targets"] == [first, first + STEP, first + 2 * STEP], "sampling frame")
    require({f.name for f in evidence.iterdir()} == {"run.json", *(f"{t}.json" for t in manifest["targets"])},
            "missing or additional observation")
    hold = dict.fromkeys(VENUES, 0)
    requests, markets, receipts = [], [], []
    for index, close in enumerate(manifest["targets"]):
        bundle = json.loads((evidence / f"{close}.json").read_bytes())
        snapshot = bundle["snapshot.json"]
        expected_order = VENUES if index % 2 == 0 else VENUES[::-1]
        require(snapshot["close_ms"] == close and snapshot["order"] == list(expected_order),
                "incorrect venue order or time")
        for venue in VENUES:
            row, hold[venue] = market_evidence(bundle, close, venue, hold[venue], requests)
            markets.append(row)
        pair = markets[-2:]
        if all(row["status"] == "ready" for row in pair):
            for row in pair:
                row["pair_arrival_ms"] = max(item["arrival_ms"] for item in pair)
        for mode in MODES:
            receipts.extend(inspect_path(bundle, close, mode))
        if index == 0:
            late = bundle["expired.log.json"]
            require(late["start_ms"] > close + LIMIT and late["exit"] == 63 and not late["files"] and
                    not any(key.startswith("expired/") for key in bundle), "late control failed")
    on_time = sum(r["spare_ms"] >= 0 for r in receipts)
    valid = sum(r["status"] == "ready" for r in markets)
    verdict = dict(kind="RR-02-shadow", ready_venue_slots=valid, expected_venue_slots=6,
                   timely_status_receipts=on_time, expected_status_receipts=18,
                   recovered_writes=sum(r["recovered"] for r in receipts),
                   recovered_ready=sum(r["recovered"] and r["status"] == "ready" for r in receipts),
                   file_gate="PASS" if on_time == 18 else "FAIL",
                   market_gate="PASS" if valid == 6 else "FAIL",
                   end_to_end="PASS" if valid == 6 and on_time == 18 else "FAIL")
    return {"requests": requests, "markets": markets, "receipts": receipts}, verdict


def export(evidence, output):
    tables, verdict = audit(evidence)
    output.mkdir(parents=True, exist_ok=False)
    for name, rows in tables.items():
        with (output / f"{name}.csv").open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    text = json.dumps(verdict, indent=2) + "\n"
    (output / "verdict.json").write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export(args.evidence, args.output)
