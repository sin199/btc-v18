"""Public perpetual archive UTC 2024-09-01 .. 12-16 (exclusive), no labels.

Run this from the experiment directory. Public requests are opt-in.
    python3 -B market_archive.py inputs
    python3 -B market_archive.py new-inputs --cache /tmp/v23-source --download
    python3 -B market_archive.py inputs --cache /tmp/v23-source

Without --cache verify archived tables, timestamps, volume, reconciliation,
source list and digests offline. A cache also verifies every original payload
and compares all derived observations. Existing outputs are only compared.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from decimal import Decimal
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import threading
import time
from zipfile import ZipFile

START, END = 1725148800000, 1734307200000
MINUTE, DAY = 60_000, 86_400_000
SLOT, MARK_STEP = DAY // 3, DAY // 6
MONTHS = ("2024-09", "2024-10", "2024-11", "2024-12")
MARKET = "https://www.okx.com/api/v5/market/"
COLUMNS = ("t", "open", "high", "low", "close", "volume")


def sources():
    for month in MONTHS:
        for m in (1, 5):
            key = f"BTCUSDT-{m}m-{month}.zip"
            url = f"https://data.binance.vision/data/futures/um/monthly/klines/BTCUSDT/{m}m/{key}"
            yield key, url
            yield key + ".CHECKSUM", url + ".CHECKSUM"
        # Links from the perpetual rates tab of https://www.okx.com/historical-data
        key = f"BTC-USDT-SWAP-fundingrates-{month}.zip"
        yield key, ("https://static.okx.com/cdn/okex/traderecords/swaprates/monthly/"
                    f"{month.replace('-', '')}/{key}?v=1001")
    for m in (5, 1):
        step = 288 * MINUTE * m
        for left in range(START, END, step):
            yield f"okx-{m}m-{left}.json", (
                MARKET + f"history-candles?instId=BTC-USDT-SWAP&bar={m}m&limit=288&after={left + step}"
            )
    yield "bn-funding.endpoint", (
        "https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT"
        f"&startTime={START - 1000}&endTime={END + 1000}&limit=1000"
    )
    for after in range(END, START - MARK_STEP, -100 * MARK_STEP):
        count = min(100, (after - START) // MARK_STEP + 1)
        yield f"okx-mark-{after}.json", (
            MARKET + "history-mark-price-candles?instId=BTC-USDT-SWAP"
            f"&bar=4H&limit={count}&after={after}"
        )


def download(cache):
    cache.mkdir(exist_ok=True, parents=True)
    stopped = threading.Event()

    def fetch(item):
        key, url = item
        path = cache / key
        if path.exists():
            return
        for trial in range(4):
            time.sleep(.52 + (1.7 ** trial if trial else 0))
            if stopped.is_set():
                raise RuntimeError("download stopped")
            proc = subprocess.run(
                ["curl", "-q", "-sS", "--max-time", "25", "--write-out", "%{http_code}", url],
                capture_output=True,
            )
            body, code = proc.stdout[:-3], proc.stdout[-3:]
            if code in (b"429", b"403", b"418"):
                stopped.set()
                raise RuntimeError(f"{url} HTTP {code.decode()}")
            if not proc.returncode and code == b"200" and body:
                if key.endswith(".json") and json.loads(body)["code"] != "0":
                    stopped.set()
                    raise RuntimeError(f"OKX API error on {url}")
                path.write_bytes(body)
                return
        raise RuntimeError(f"download failed for {url}")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch, sources()))


def archive_csv(path):
    with ZipFile(path) as z:
        assert z.namelist() == [path.stem + ".csv"]
        with io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8") as f:
            yield from csv.reader(f)


def read_okx(path):
    data = json.loads(path.read_bytes())
    assert data["code"] == "0"
    return data["data"]


def candles(cache, venue, m):
    step = m * MINUTE
    if venue == "bn":
        for month in MONTHS:
            path = cache / f"BTCUSDT-{m}m-{month}.zip"
            digest = (cache / (path.name + ".CHECKSUM")).read_text().split()[0]
            assert sha256(path.read_bytes()).hexdigest() == digest
            for r in archive_csv(path):
                if r[0] == "open_time" or int(r[0]) >= END:
                    continue
                assert len(r) == 12 and int(r[6]) == int(r[0]) + step - 1
                assert (int(r[8]) > 0) == (Decimal(r[5]) > 0)
                yield (int(r[0]) + step, *map(Decimal, r[1:6]), Decimal(r[7]))
    else:
        for left in range(START, END, 288 * step):
            bars = read_okx(cache / f"okx-{m}m-{left}.json")
            assert len(bars) == 288
            for r in reversed(bars):
                assert len(r) == 9 and r[8] == "1" and Decimal(r[5]) / 100 == Decimal(r[6])
                yield (int(r[0]) + step, *map(Decimal, r[1:5]), Decimal(r[6]), Decimal(r[7]))


def settlements(cache):
    grid = list(range(START, END + 1, SLOT))
    bn, okx, marks = {}, {}, {}
    for item in json.loads((cache / "bn-funding.endpoint").read_bytes()):
        stamp = int(item["fundingTime"])
        t = (stamp + SLOT // 2) // SLOT * SLOT
        assert abs(stamp - t) <= 1000 and t not in bn and item["symbol"] == "BTCUSDT"
        bn[t] = Decimal(item["fundingRate"]), Decimal(item["markPrice"])
    for month in MONTHS:
        rows = archive_csv(cache / f"BTC-USDT-SWAP-fundingrates-{month}.zip")
        assert next(rows) == ["instrument_name", "funding_rate", "funding_time"]
        for inst, rate, stamp in rows:
            assert inst == "BTC-USDT-SWAP"
            t = int(stamp)
            if START <= t <= END:
                assert t not in okx
                okx[t] = Decimal(rate)
    # OKX monthly archives omit the mark. Use the close of the completed 4H
    # mark-price bar ending at settlement as a PnL proxy, never a feature.
    for after in range(END, START - MARK_STEP, -100 * MARK_STEP):
        rows = read_okx(cache / f"okx-mark-{after}.json")
        assert len(rows) == min(100, (after - START) // MARK_STEP + 1)
        for i, row in enumerate(rows):
            t = int(row[0]) + MARK_STEP
            assert t == after - i * MARK_STEP and t not in marks and row[5] == "1"
            o, h, l, c = map(Decimal, row[1:5])
            assert 0 < l <= min(o, c) <= max(o, c) <= h and h.is_finite()
            marks[t] = c
    assert sorted(bn) == grid == sorted(okx)
    assert sorted(marks) == list(range(START, END + 1, MARK_STEP))
    return {"bn": [(t, *bn[t]) for t in grid], "okx": [(t, okx[t], marks[t]) for t in grid]}


def reconcile(data, venue):
    for m, bars in data.items():
        step = m * MINUTE
        assert len(bars) == (END - START) // step
        for i, (t, o, h, l, c, v, *quote) in enumerate(bars):
            assert t == START + (i + 1) * step
            assert 0 < l <= min(o, c) <= max(o, c) <= h and h.is_finite()
            assert v.is_finite() and (v > 0 or (v == 0 and l == h))
            if quote:
                assert len(quote) == 1 and l * v <= quote[0] <= h * v
        zeros = sum(r[5] == 0 for r in bars)
        assert zeros == ({1: 89, 5: 16}[m] if venue == "bn" else 0)
        print(venue, f"{m}m", len(bars), "zero volume", zeros)
    for i, bar in enumerate(data[5]):
        group = data[1][i * 5:i * 5 + 5]
        # Zero-volume minutes can carry a stale close through a gap.
        # The venue OHLC uses actual trades if the block has any.
        traded = [r for r in group if r[5] > 0] or group
        agg = (group[-1][0], traded[0][1], max(r[2] for r in traded),
               min(r[3] for r in traded), traded[-1][4],
               *(sum(r[j] for r in group) for j in range(5, len(bar))))
        assert agg == bar, (venue, bar[0], agg, bar)


def table(path, header, data):
    if data is not None:
        text = ",".join(header) + "\n" + "".join(
            ",".join(map(str, r)) + "\n" for r in data
        )
        raw = text.encode()
        if not path.exists():
            path.write_bytes(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw)
    body = path.read_bytes()
    if path.suffix == ".gz":
        body = gzip.decompress(body)
    if data is not None and raw != body:
        raise ValueError(f"{path} does not match source-derived table")
    rows = csv.reader(io.StringIO(body.decode()))
    assert tuple(next(rows)) == header
    parsed = [(int(r[0]), *map(Decimal, r[1:])) for r in rows]
    assert all(len(r) == len(header) for r in parsed)
    return parsed, sha256(body).hexdigest()


def require_exact(path, body, build):
    if build and not path.exists():
        path.write_bytes(body)
    if body != path.read_bytes():
        raise ValueError(f"{path} not reproducible")


def verify(out, cache):
    build = cache is not None
    if build:
        out.mkdir(exist_ok=True, parents=True)
    manifest = out / "market-sources.csv"
    if build:
        digests = {key: sha256((cache / key).read_bytes()).hexdigest() for key, _ in sources()}
    else:
        with manifest.open() as f:
            digests = {r["file"]: r["sha256"] for r in csv.DictReader(f)}
    assert len(digests) == 664
    assert all(len(s) == 64 and int(s, 16) >= 0 for s in digests.values())
    listing = "file,url,sha256\n" + "".join(
        f"{key},{url},{digests[key]}\n" for key, url in sorted(sources())
    )
    require_exact(manifest, listing.encode(), build)

    checks = {manifest.name: sha256(listing.encode()).hexdigest()}
    funding = settlements(cache) if build else {}
    for venue in ("bn", "okx"):
        bars = {}
        for m in (5, 1):
            name = f"{venue}-{m}m.csv.gz"
            source = list(candles(cache, venue, m)) if build else None
            rows, checks[name] = table(
                out / name, COLUMNS,
                (r[:6] for r in source) if build else None,
            )
            bars[m] = source if build else rows
        reconcile(bars, venue)
        del bars, rows, source
        name = f"{venue}-funding.csv"
        fees, checks[name] = table(out / name, ("t", "rate", "mark"), funding.get(venue))
        assert [t for t, _, _ in fees] == list(range(START, END + 1, SLOT))
        assert all(abs(r) < 1 and p.is_finite() and p > 0 for _, r, p in fees)
        print(venue, "funding slots", len(fees))
    listing = "file,uncompressed_sha256\n" + "".join(
        f"{name},{digest}\n" for name, digest in sorted(checks.items())
    )
    require_exact(out / "market-digests.csv", listing.encode(), build)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Python assertions must be enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    if args.download:
        if not args.cache:
            parser.error("--download requires --cache")
        download(args.cache)
    verify(args.out, args.cache)
