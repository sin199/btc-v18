"""Anonymous REST probes for the single five-minute bar specified by the run."""
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab"))
import collect
from core import F, VENUES, canonical, digest, need, now, put
from data import validate_bar

DEADLINE = 60_000
OFFSETS = (1_000, 8_000, 22_000, 42_000)


def urls(venue, close):
    if venue == "bn":
        common = dict(interval="5m", startTime=close - F, endTime=close - 1, limit=1)
        return {
            "clock": collect.BN + "/time",
            "swap": collect.BN + "/klines?" + urlencode(dict(symbol="BTCUSDT", **common)),
            "index": collect.BN + "/indexPriceKlines?" + urlencode(dict(pair="BTCUSDT", **common)),
            "mark": collect.BN + "/markPriceKlines?" + urlencode(dict(symbol="BTCUSDT", **common)),
        }
    result = {"clock": collect.OK + "/public/time"}
    for key, path in (("swap", "candles"), ("index", "index-candles"), ("mark", "mark-price-candles")):
        instrument = "BTC-USDT" if key == "index" else "BTC-USDT-SWAP"
        args = dict(instId=instrument, bar="5m", after=close, limit=2)
        result[key] = collect.OK + "/market/" + path + "?" + urlencode(args)
    return result


def wait_until(target):
    while (left := target - now()) > 0:
        time.sleep(min(left / 1000, 20))


def retry_time(value, received):
    if value.isdigit():
        return received + int(value) * 1000
    try:
        return int(parsedate_to_datetime(value).timestamp() * 1000)
    except (TypeError, ValueError, OverflowError):
        return received + 60_000


def get(url):
    # Capture the body exactly, excluding response headers and proxy diagnostics.
    command = ["curl", "-q", "--silent", "--max-time", "6", "--write-out",
               "\\n%{http_code}\\n%header{retry-after}", url]
    sent = now()
    start = time.monotonic_ns()
    proc = subprocess.run(command, capture_output=True)
    received = now()
    elapsed = (time.monotonic_ns() - start) // 1_000
    raw, status, retry = proc.stdout.rsplit(b"\n", 2)
    packet = dict(url=url, sent_ms=sent, received_ms=received, elapsed_us=elapsed,
                  http=int(status), curl_exit=proc.returncode, size=len(raw), sha256=digest(raw))
    if retry or packet["http"] == 429:
        packet["retry_ms"] = retry_time(retry.decode("ascii", "replace"), received)
    if proc.returncode == 0 and packet["http"] == 200:
        try:
            json.loads(raw)
            packet["raw"] = raw.decode("utf-8")
        except (UnicodeError, ValueError):
            pass
    return packet


def accept(venue, close, packets):
    problems = []
    for name, part in packets.items():
        if "raw" not in part:
            problems.append(f"{name}:http{part['http']}/curl{part['curl_exit']}")
        elif not close <= part["sent_ms"] <= part["received_ms"] <= close + DEADLINE:
            problems.append(f"{name}:time")
    if problems:
        return None, ",".join(problems)
    try:
        response = {k: dict(sent_ms=p["sent_ms"], received_ms=p["received_ms"],
                            body=json.loads(p["raw"])) for k, p in packets.items()}
        clock = response["clock"]
        if venue == "okx":
            need(all(x["body"]["code"] == "0" for x in response.values()), "api error")
        server = int(clock["body"]["serverTime"] if venue == "bn" else clock["body"]["data"][0]["ts"])
        need(server >= close and abs(2 * server - clock["sent_ms"] - clock["received_ms"]) <= 10_000,
             "stale or skewed clock")
        need(packets["clock"]["elapsed_us"] <= 6_000_000, "slow clock")
        # The Lab normalizer expects a funding list. This experiment consumes only prices.
        response["funding"] = {"body": [] if venue == "bn" else {"data": []}}
        rows, _ = collect.normalize({"venue": venue, "responses": response}, digest(canonical(packets)))
        target = [r for r in rows if r["t"] == close - F]
        need(len(target) == 1, "incomplete closed bar")
        bar = validate_bar(target[0])
        bar["available_ms"] = max(p["received_ms"] for p in packets.values())
        return bar, "ready"
    except (KeyError, TypeError, ValueError, IndexError, OverflowError) as exc:
        return None, str(exc)[:100]


def observe(folder, close, hold):
    selected = {}
    attempts = {k: [] for k in VENUES}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for offset in OFFSETS:
            wait_until(close + offset)
            active = [k for k in VENUES if k not in selected and hold[k] <= now()]
            jobs = {k: {name: pool.submit(get, url) for name, url in urls(k, close).items()}
                    for k in active}
            for k in active:
                packets = {name: task.result() for name, task in jobs[k].items()}
                for p in packets.values():
                    hold[k] = max(hold[k], p.get("retry_ms", 0))
                    if p["http"] == 451:
                        hold[k] = max(hold[k], close + DEADLINE)
                bar, reason = accept(k, close, packets)
                attempt = dict(offset_ms=offset, packets=packets, status=reason)
                put(folder / f"{k}-{offset}.json", attempt)
                attempts[k].append(digest(canonical(attempt)))
                if bar:
                    selected[k] = bar
                print(close, k, offset, reason, flush=True)
            if all(k in selected or hold[k] > close + OFFSETS[-1] for k in VENUES):
                break
    return {k: dict(status="ready" if k in selected else "missing",
                    bar=selected.get(k), attempts=attempts[k]) for k in VENUES}
