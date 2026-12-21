"""Collect only the public 1m windows needed for the frozen V23 cohort."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import subprocess
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

import pandas as pd

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "foundation/results/ledger.csv"
STEP = 300_000
MINUTE = 60_000
COLUMNS = ("venue", "parent", "t", "open", "high", "low", "close")


def cohort():
    rows = pd.read_csv(BASE)
    chosen = rows[(rows.first25_bar == 3) | ((rows.first25_bar > 3) & (rows.first25_side == 2))]
    keys = set(zip(chosen.venue, chosen.t + (chosen.first25_bar - 1) * STEP))
    if len(keys) != 101:
        raise ValueError(f"Unexpected frozen cohort size: {len(keys)}")
    return sorted(keys)


def source(venue, start):
    if venue == "bn":
        date = datetime.fromtimestamp(start / 1000, timezone.utc).strftime("%Y-%m-%d")
        name = f"BTCUSDT-1m-{date}"
        return (f"https://data.binance.vision/data/futures/um/daily/klines/BTCUSDT/1m/{name}.zip", name)
    args = urlencode(dict(instId="BTC-USDT-SWAP", bar="1m", after=start + STEP, limit=5))
    return f"https://www.okx.com/api/v5/market/history-candles?{args}", None


def fetch(url):
    req = Request(url, headers={"User-Agent": "BTC-V23-Research/1.0", "Cache-Control": "no-cache"})
    for attempt in range(3):
        try:
            with urlopen(req, timeout=8) as response:
                if response.status != 200 or response.geturl() != url:
                    raise ValueError("unexpected response")
                return response.read()
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(.5 + attempt)


def extract(venue, item, raw, name, url):
    digest = hashlib.sha256(raw).hexdigest()
    checksum = ""
    if venue == "bn":
        checksum = fetch(url + ".CHECKSUM").decode().split()[0]
        if digest != checksum:
            raise ValueError("archive checksum")
        with ZipFile(io.BytesIO(raw)) as zipped, zipped.open(name + ".csv") as stream:
            rows = [r for r in csv.reader(io.TextIOWrapper(stream, encoding="utf-8"))
                    if r and r[0].isdigit() and item <= int(r[0]) < item + STEP]
    else:
        doc = json.loads(raw)
        rows = doc["data"]
        if doc["code"] != "0" or any(r[8] != "1" for r in rows):
            raise ValueError("unconfirmed candle response")
    return sorted(rows, key=lambda r: int(r[0])), digest, checksum


def download(key):
    venue, item = key
    url, name = source(venue, item)
    info = dict(venue=venue, parent=item, url=url, response_sha256="", official_sha256="", status="ok")
    try:
        candles, digest, official = extract(venue, item, fetch(url), name, url)
        info.update(response_sha256=digest, official_sha256=official)
        if [int(r[0]) for r in candles] != list(range(item, item + STEP, MINUTE)):
            raise ValueError("incomplete or misaligned")
        return info, [(venue, item, *r[:5]) for r in candles]
    except (ValueError, URLError, TimeoutError, BadZipFile, KeyError, IndexError) as e:
        return {**info, "status": str(e)}, []


def run(out):
    if out.exists():
        raise FileExistsError(out)
    subprocess.run(["sha256sum", "--quiet", "-c", "INPUTS.sha256"], cwd=HERE, check=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(download, cohort()))
    out.mkdir(parents=True, exist_ok=False)
    info = pd.DataFrame([log for log, _ in results])
    info.to_csv(out / "sources.csv", index=False)
    with (out / "bars.csv").open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows(row for _, bars in results for row in bars)
    print(info.groupby(["venue", "status"]).size().to_string())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    run(parser.parse_args().out)
