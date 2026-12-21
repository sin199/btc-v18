"""Resolve the two remaining V23 minute intervals with adjacent public trades."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
from urllib.parse import urlencode
from zipfile import ZipFile

import numpy as np

from collect import HERE, fetch


NAME = "BTC-USDT-SWAP"
OUT = HERE / "results" / "ledger.csv"
EPS = Decimal("0.00000001")


def read(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def windows():
    tasks = []
    for row in read(OUT):
        if row["calendar"] != "V23" or row["rule"] != "V23" or row["joint"] != "True":
            continue
        for delay in (15, 89):
            if row[f"state{delay}"] == "time_uncertain":
                tasks.append(dict(venue=row["venue"], i=int(row["i"]), t=int(row["t"]), delay=delay,
                                  start=int(float(row["touch_open"])), side=int(row["side"])))
    if sorted((r["venue"], r["delay"]) for r in tasks) != [("bn", 15), ("okx", 89)]:
        raise ValueError("unexpected frozen cohort")
    return tasks


def binance(start, archive, signature):
    day = datetime.fromtimestamp(start / 1000, tz=timezone.utc).date()
    name = f"BTCUSDT-trades-{day}"
    url = f"https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/{name}.zip"
    archive_data = archive.read_bytes()
    checksum = hashlib.sha256(archive_data).hexdigest()
    manifest = signature.read_text().split()
    if manifest != [checksum, name + ".zip"]:
        raise ValueError("Binance published checksum or filename mismatch")
    trades, prior = [], None
    with ZipFile(io.BytesIO(archive_data)) as z, z.open(name + ".csv") as data:
        for r in csv.reader(io.TextIOWrapper(data, encoding="utf-8")):
            if not r or not r[0].isdigit():
                continue
            trade = (int(r[0]), int(r[4]), r[1])
            t = trade[1]
            if t < start:
                prior = trade
            else:
                trades.append(trade)
                if t >= start + 60_000:
                    break
    return [prior, *trades], [dict(url=url, sha256=checksum, official=checksum)]


def okx(start):
    params = dict(instId=NAME, type=2, after=start + 61_000, limit=100)
    pages, trades = [], []
    for _ in range(30):
        url = "https://www.okx.com/api/v5/market/history-trades?" + urlencode(params)
        raw = fetch(url)
        pages.append(dict(url=url, sha256=hashlib.sha256(raw).hexdigest()))
        result = json.loads(raw)
        if result.get("code") != "0" or not result.get("data"):
            raise ValueError("OKX empty trade page")
        page = []
        for obj in result["data"]:
            if obj["instId"] != NAME or Decimal(obj["sz"]) <= 0:
                raise ValueError("wrong OKX trade instrument or size")
            page.append((int(obj["tradeId"]), int(obj["ts"]), obj["px"]))
        trades.extend(page)
        if min(row[1] for row in page) < start:
            break
        params.update(type=1, after=min(row[0] for row in page))
    return trades, pages


def okx_archive(start, archive):
    archive_zone = timezone(timedelta(hours=8))
    date = datetime.fromtimestamp(start / 1000, tz=archive_zone).date()
    name = f"BTC-USDT-SWAP-trades-{date}"
    url = f"https://www.okx.com/cdn/okex/traderecords/trades/daily/{date:%Y%m%d}/{name}.zip"
    raw = archive.read_bytes()
    rows, prior = [], None
    with ZipFile(io.BytesIO(raw)) as zipped:
        if zipped.testzip() is not None:
            raise ValueError("OKX archive CRC")
        with zipped.open(name + ".csv") as data:
            for row in csv.DictReader(io.TextIOWrapper(data, encoding="utf-8")):
                trade = (int(row["trade_id"]), int(row["created_time"]), row["price"])
                if row["instrument_name"] != NAME:
                    raise ValueError("wrong archived OKX instrument")
                if trade[1] < start:
                    prior = trade
                else:
                    rows.append(trade)
                    if trade[1] >= start + 60_000:
                        break
    return [prior, *rows], [dict(url=url, sha256=hashlib.sha256(raw).hexdigest(), zip_crc="verified")]


def slice_ticks(rows, start):
    seq = sorted(rows)
    prior = [r for r in seq if r[1] < start]
    later = [r for r in seq if r[1] >= start + 60_000]
    if not prior or not later:
        raise ValueError("unbracketed minute")
    return [prior[-1], *(r for r in seq if start <= r[1] < start + 60_000), later[0]]


def validate(r, evidence, minute):
    rows = evidence["ticks"]
    if len(rows)<3 or not (rows[0][1] < r["start"] <= rows[1][1] and
                           rows[-2][1] < r["start"] + 60_000 <= rows[-1][1]):
        raise ValueError("trade coverage")
    for left, right in zip(rows, rows[1:]):
        if left[0] + 1 != right[0] or left[1] > right[1]:
            raise ValueError("trade ID or time gap")
    prices = [Decimal(z[2]) for z in rows[1:-1]]
    if [prices[0], max(prices), min(prices), prices[-1]] != [
            Decimal(minute[s]) for s in ("open", "high", "low", "close")]:
        raise ValueError("trade-to-minute aggregate mismatch")
    name, fields = ("binance.bin", 10) if r["venue"] == "bn" else ("okx.bin", 9)
    data = np.memmap(HERE.parents[2] / name, "<f8", mode="r").reshape(-1, fields)
    candle = data[r["i"]]
    if candle[0] + 300_000 != r["t"]:
        raise ValueError("archive clock mismatch")
    reference = Decimal(str(candle[4]))
    boundary = reference / 400 - EPS
    index = next(j for j, p in enumerate(prices, start=1) if abs(p - reference) >= boundary)
    trade_id, at, quote = rows[index]
    side = 1 if Decimal(quote) > reference else -1
    lead = at - r["t"] - r["delay"] * 1000
    return {**r, "reference": str(reference), "id": trade_id, "touch_ms": at, "price": quote,
            "lead_ms": lead, "first_side": side, "confirmed": side == r["side"] and lead >= 600000}


def run(out, archive, signature, okx_zip, offline):
    subprocess.run(["sha256sum", "--quiet", "-c", "INPUTS.sha256"], cwd=HERE, check=True)
    subprocess.run(["sha256sum", "--quiet", "-c", "PRICES.sha256"], cwd=HERE, check=True)
    tasks = windows()
    minutes = {(r["venue"], int(r["t"])):r for r in read(HERE / "prices" / "bars.csv")}
    output = out / "proof.json.gz"
    if offline:
        saved = json.loads(gzip.decompress(output.read_bytes()))
        records = saved["records"]
    else:
        if out.exists():
            raise FileExistsError(out)
        records = {}
        for r in tasks:
            venue = r["venue"]
            try:
                if venue == "bn":
                    trades, pages = binance(r["start"], archive, signature)
                elif okx_zip is not None:
                    trades, pages = okx_archive(r["start"], okx_zip)
                else:
                    trades, pages = okx(r["start"])
                records[venue] = dict(pages=pages, ticks=slice_ticks(trades, r["start"]))
            except (OSError, ValueError, KeyError) as e:
                records[venue] = dict(error=str(e))
    answers = []
    for r in tasks:
        evidence = records[r["venue"]]
        if "error" in evidence:
            answers.append(dict(**r, status="unresolved", error=evidence["error"]))
            continue
        try:
            proof = validate(r, evidence, minutes[r["venue"], r["start"]])
        except (ValueError, StopIteration) as e:
            answers.append(dict(**r, status="unresolved", error=str(e) or "no first-touch trade"))
        else:
            answers.append(dict(**proof, status="verified"))
    if offline:
        if answers != saved["answers"]:
            raise ValueError("tick outcome mismatch")
    else:
        out.mkdir(exist_ok=False)
        text = json.dumps(dict(records=records, answers=answers), separators=(",", ":")) + "\n"
        output.write_bytes(gzip.compress(text.encode(), mtime=0))
    print(json.dumps(answers, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--archive", type=Path)
    ap.add_argument("--checksum", type=Path)
    ap.add_argument("--okx-archive", type=Path)
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    if not args.offline and (args.archive is None or args.checksum is None):
        ap.error("Binance archive and original checksum file required")
    run(args.out, args.archive, args.checksum, args.okx_archive, args.offline)
