"""Retrieve supplementary public observations. Offline runs use the frozen CSVs."""
import argparse
import csv
import json
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

START = 1765843200000
DAY = 86_400_000
END = START + 365 * DAY
BINANCE = "https://fapi.binance.com/fapi/v1"
OKX = "https://www.okx.cab/api/v5"
SYMBOL = "BTC-USDT-SWAP"


def get(base, path, **query):
    url = base + path + "?" + urlencode(query)
    for attempt in range(4):
        try:
            with urlopen(Request(url, headers={"User-Agent": "BTC-V18-research/1"}), timeout=25) as response:
                body = json.load(response)
            if isinstance(body, dict):
                if body["code"] != "0":
                    raise ValueError(f"{url}: {body}")
                return body["data"]
            return body
        except (URLError, TimeoutError):
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def binance_funding():
    cursor = START - DAY
    while cursor < END:
        page = get(BINANCE, "/fundingRate", symbol="BTCUSDT", startTime=cursor,
                   endTime=END - 1, limit=1000)
        if not page:
            break
        for row in page:
            yield int(row["fundingTime"]), float(row["fundingRate"]), float(row["markPrice"])
        cursor = int(page[-1]["fundingTime"]) + 1


def okx_backwards(path, timestamp, cursor_field, **query):
    cursor = END
    while cursor > START - 3 * DAY:
        page = get(OKX, path, **query, **{cursor_field: cursor})
        if not page:
            break
        retained = [row for row in page if START - 3 * DAY <= timestamp(row) < cursor]
        if not retained:
            break
        yield from retained
        cursor = min(map(timestamp, retained))
        time.sleep(0.30)


def okx_funding():
    for row in okx_backwards("/public/funding-rate-history", lambda row: int(row["fundingTime"]),
                             "after", instId=SYMBOL, limit=100):
        yield int(row["fundingTime"]), float(row["realizedRate"]), ""


def okx_oi():
    for row in okx_backwards("/rubik/stat/contracts/open-interest-history", lambda row: int(row[0]),
                             "end", instId=SYMBOL, period="1D", limit=100):
        yield int(row[0]), float(row[1]), float(row[2])


def candle_checks():
    for day in [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330, 364]:
        start = START + day * DAY + 12 * 3_600_000
        for row in get(BINANCE, "/klines", symbol="BTCUSDT", interval="5m",
                       startTime=start, limit=3):
            yield "bn", int(row[0]), *(float(value) for value in row[1:6]), float(row[7])
        for row in get(OKX, "/market/history-candles", instId=SYMBOL, bar="5m",
                       after=start + 900_000, limit=3):
            if row[-1] != "1":
                raise ValueError(f"Unconfirmed historical bar: {row}")
            yield "okx", int(row[0]), *(float(value) for value in row[1:5]), float(row[6]), float(row[7])
        time.sleep(0.30)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    sources = {
        "bn-funding": (binance_funding, ("ts_ms", "rate", "mark")),
        "okx-funding": (okx_funding, ("ts_ms", "rate", "mark")),
        "okx-daily-oi": (okx_oi, ("ts_ms", "contracts", "btc")),
        "candle-checks": (candle_checks, ("venue", "open_ms", "open", "high", "low", "close", "btc", "quote")),
    }
    for name, (source, columns) in sources.items():
        rows = sorted(source())
        keys = [row[:2] if name == "candle-checks" else row[0] for row in rows]
        if not rows or len(set(keys)) != len(keys):
            raise ValueError(f"Empty or duplicate observations for {name}")
        with (args.output / f"{name}.csv").open("w", newline="") as output:
            writer = csv.writer(output, lineterminator="\n")
            writer.writerow(columns)
            writer.writerows(rows)
        print(name, len(rows), keys[0], keys[-1], flush=True)


if __name__ == "__main__":
    main()
