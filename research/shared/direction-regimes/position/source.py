"""Public Binance BTCUSDT U-margined futures metrics. No credentials or trading API."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
import argparse
import csv
import re
import subprocess
from zipfile import ZipFile

from near.archive import check, fingerprint

ROOT = Path(__file__).resolve().parent
URL = "https://data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/"
FROM = date(2023, 7, 30)
UNTIL = date(2026, 12, 1)
DAYS = [(FROM + timedelta(days=i)).isoformat() for i in range((UNTIL - FROM).days)]
FIELDS = ["day", "url", "status", "sha256", "checksum_sha256", "bytes"]


def verify(*stems):
    for stem in stems:
        for row in (ROOT / (stem + ".sha256")).read_text().splitlines():
            code, name = row.split()
            check(fingerprint(ROOT / name) == code, "pinned input changed " + name)


def fetch(name):
    call = ["curl", "--silent", "--show-error", "--location", "--proto", "=https",
            "--retry", "3", "--retry-delay", "2", "--max-time", "30", "--output", "-",
            "--write-out", "%{http_code}", URL + name]
    data = subprocess.check_output(call)
    code = data[-3:]
    check(code in (b"200", b"404"), (name, code))
    return data[:-3] if code == b"200" else None


def inspect(cache, day, online=False, missing=False):
    check(day in DAYS, "outside registered time range")
    name = f"BTCUSDT-metrics-{day}.zip"
    archive, sig = cache / name, cache / (name + ".CHECKSUM")
    if missing and not online:
        check(not archive.exists() and not sig.exists(), "unregistered cache entry")
        return [day, URL + name, "missing_404", "", "", 0]
    for f in (sig, archive):
        if not f.exists():
            check(online, f"missing cache file {f.name}")
            data = fetch(f.name)
            if data is None and f == sig:
                check(not archive.exists() and fetch(name) is None, "missing checksum only " + name)
                return [day, URL + name, "missing_404", "", "", 0]
            check(data is not None, "missing archive only " + name)
            with f.open("xb") as writer:
                writer.write(data)
    expected, original = sig.read_text(encoding="ascii").split()
    check(re.fullmatch("[0-9a-f]{64}", expected) and original.lstrip("*") == name, "checksum filename")
    check(fingerprint(archive) == expected, "checksum failed " + day)
    with ZipFile(archive) as zipped:
        check(zipped.namelist() == [name[:-4] + ".csv"] and zipped.testzip() is None, "contents " + day)
    return [day, URL + name, "ok", expected, sha256(sig.read_bytes()).hexdigest(), archive.stat().st_size]


def download(cache, target, workers=4):
    check(1 <= workers <= 6, "worker count")
    check(not cache.resolve().is_relative_to(ROOT.parent), "keep data outside research tree")
    cache.mkdir(exist_ok=True, parents=True)
    rows = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, row in enumerate(pool.map(lambda d: inspect(cache, d, True), DAYS), 1):
            rows.append(row)
            if i % 100 == 0 or i == len(DAYS):
                print(i, "of", len(DAYS), row[0], flush=True)
    with target.open("x", newline="") as fh:
        out = csv.writer(fh, lineterminator="\n")
        out.writerow(FIELDS)
        out.writerows(rows)
    print("Missing", [r[0] for r in rows if r[2] != "ok"])
    if (ROOT / "sources.csv").exists():
        check(fingerprint(target) == fingerprint(ROOT / "sources.csv"), "different public archive")


def archives(cache):
    verify("SOURCES")
    with (ROOT / "sources.csv").open() as fh:
        header, *rows = list(csv.reader(fh))
    check(header == FIELDS and [r[0] for r in rows] == DAYS, "source calendar")
    for row in rows:
        current = inspect(cache, row[0], missing=row[2] == "missing_404")
        check(list(map(str, current)) == row, "unverified file " + row[0])
        if row[2] == "ok":
            yield row[0], cache / row[1].split("/")[-1]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cache", type=Path)
    p.add_argument("manifest", type=Path)
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args()
    download(args.cache, args.manifest, args.workers)
