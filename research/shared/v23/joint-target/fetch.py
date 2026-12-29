"""Freeze public BTC perpetual inputs for the V23 joint-target extension.

UTC opening days 2026-12-17 (warm-up) through 2026-12-28. Output t is close
time, volume is BTC. The decision series starts at row 288 and excludes the
final 12 rows. OKX funding uses the actual realized rate and the confirmed
five-minute mark close at the settlement boundary as a valuation proxy.
Run with a new output directory to collect. Add --verify for offline replay.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import subprocess
import time

START = int(datetime(2026, 12, 17, tzinfo=timezone.utc).timestamp() * 1000)
STEP = 300_000
END = START + 12 * 288 * STEP
SLOT = 96 * STEP
SLOTS = range(START, END + 1, SLOT)
BN = "https://fapi.binance.com/fapi/v1/"
OK = "https://www.okx.com/api/v5/"
PAIR = "BTC-USDT-SWAP"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pages(venue):
    # Fetch from newest to oldest, repeating one full candle across each seam.
    end = END
    while end > START:
        size = min((end-START)//STEP, 1000 if venue == "bn" else 100)
        start = end - size*STEP
        if venue == "bn":
            url = (BN+"klines?symbol=BTCUSDT&interval=5m"
                   +f"&startTime={start}&endTime={end-1}&limit={size}")
        else:
            url = OK+f"market/history-candles?instId={PAIR}&bar=5m&after={end}&limit={size}"
        yield f"{venue}-{start}", url, start, end
        if start == START:
            break
        end = start+STEP


def requests():
    for venue in ("bn", "okx"):
        for key, url, _, _ in pages(venue):
            yield key, url
    yield "bn-funding", (BN+"fundingRate?symbol=BTCUSDT"
                         +f"&startTime={START-1000}&endTime={END+1000}&limit=100")
    yield "okx-funding", OK+f"public/funding-rate-history?instId={PAIR}&after={END+1001}&limit={len(SLOTS)}"
    for t in SLOTS:
        yield f"okx-mark-{t}", OK+f"market/history-mark-price-candles?instId={PAIR}&bar=5m&after={t}&limit=1"


def collect(item):
    key, url = item
    for attempt in range(4):
        try:
            time.sleep(.35)
            raw = subprocess.check_output(["curl", "-q", "-fsS", "--max-time", "20", url])
            unpack(url, raw)
            return key, raw
        except (subprocess.CalledProcessError, ValueError):
            if attempt == 3:
                raise
            time.sleep(2**attempt)


def unpack(url, raw):
    data = json.loads(raw)
    if url.startswith(OK):
        require(data.get("code") == "0", f"OKX API error: {url}")
        data = data["data"]
    require(isinstance(data, list) and data, f"Invalid public reply: {url}")
    return data


def ohlc(row):
    o, high, low, c = map(float, row[1:5])
    require(0 < low <= min(o,c) <= max(o,c) <= high < math.inf
            and math.isfinite(o) and math.isfinite(c), f"Invalid OHLC at {row[0]}")
    return o, high, low, c


def bars(venue, data):
    out = {}
    for key, _, start, end in pages(venue):
        page = sorted(data[key], key=lambda row: int(row[0]))
        require([int(row[0]) for row in page] == list(range(start, end, STEP)), f"Gap or duplicate: {key}")
        for row in page:
            t = int(row[0])+STEP
            if venue == "okx":
                require(row[8] == "1", f"Unconfirmed OKX close: {t}")
                volume = float(row[6])
            else:
                require(int(row[6]) == t-1, f"Incorrect Binance close: {t}")
                volume = float(row[5])
            o, high, low, c = ohlc(row)
            require(0 < volume < math.inf and low-.01 <= float(row[7])/volume <= high+.01,
                    f"Invalid volume or turnover: {venue} {t}")
            if t in out:
                require(t == end and out[t] == row, f"Conflicting page seam: {venue} {t}")
            out[t] = row
    require(sorted(out) == list(range(START+STEP, END+1, STEP)), f"Incomplete {venue} calendar")
    return [(t, *ohlc(out[t]), float(out[t][6 if venue=="okx" else 5])) for t in sorted(out)]


def funding(venue, data):
    rows = sorted(data[venue+"-funding"], key=lambda row: int(row["fundingTime"]))
    out = []
    for t, row in zip(SLOTS, rows, strict=True):
        require(abs(int(row["fundingTime"])-t) <= 1000, f"Missing {venue} settlement: {t}")
        if venue == "bn":
            require(row["symbol"] == "BTCUSDT", "Wrong Binance symbol")
            rate, mark = float(row["fundingRate"]), float(row["markPrice"])
        else:
            require(row["instId"] == PAIR, "Wrong OKX instrument")
            rate = float(row["realizedRate"])
            bar, = data[f"okx-mark-{t}"]
            require(int(bar[0])+STEP == t and bar[-1] == "1", f"Unconfirmed OKX mark: {t}")
            mark = ohlc(bar)[3]
        require(abs(rate) < 1 and 0 < mark < math.inf, f"Invalid settlement: {venue} {t}")
        out.append((t, rate, mark))
    return out


def table(header, rows):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header.split(","))
    writer.writerows(rows)
    return buf.getvalue().encode()


def run(folder, verify):
    specs = list(requests())
    if verify:
        raw = {key: gzip.decompress((folder/"raw"/(key+".json.gz")).read_bytes()) for key, _ in specs}
    else:
        require(time.time()*1000 > END+1000, "Window not yet closed")
        require(not folder.exists(), "Use a new directory")
        with ThreadPoolExecutor(max_workers=3) as pool:
            raw = dict(pool.map(collect, specs))
    data = {key: unpack(url, raw[key]) for key, url in specs}
    files = {"sources.csv": table("file,url,rows,raw_sha256", [
        ("raw/"+key+".json.gz", url, len(data[key]), hashlib.sha256(raw[key]).hexdigest())
        for key, url in specs])}
    for venue in ("bn", "okx"):
        candles, fees = bars(venue, data), funding(venue, data)
        files[venue+".csv.gz"] = table("t,open,high,low,close,volume", candles)
        files[venue+"-funding.csv"] = table("t,rate,mark", fees)
        print(venue, len(candles), "closed candles,", len(fees), "settlements")
    if not verify:
        folder.mkdir(parents=True)
        (folder/"raw").mkdir()
        files.update({"raw/"+k+".json.gz": v for k,v in raw.items()})
    for name, value in files.items():
        path = folder/name
        if verify:
            frozen = path.read_bytes()
            require((gzip.decompress(frozen) if name.endswith(".gz") else frozen) == value,
                    f"Archive mismatch: {name}")
        else:
            with path.open("xb") as f:
                f.write(gzip.compress(value, mtime=0) if name.endswith(".gz") else value)
    print("Verified" if verify else "Saved", len(specs), "official exchange responses")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    run(args.directory, args.verify)
