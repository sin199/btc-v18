"""Resume the byte-for-byte same trade-day verification via Binance's public S3 archive."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

from margin_clock.common import check, filehash
from .flow import verify
from .prints import extract, jobs, name, run


def fetch(dst, item):
    filename = "BTCUSDT-trades-"+item.date+".zip"
    path = "data/futures/um/daily/trades/BTCUSDT/"+filename
    check(item.url == "https://data.binance.vision/"+path, "daily key")
    for suffix in (".CHECKSUM", ""):
        target = dst/(filename+suffix)
        for prefix in ("https://s3.ap-northeast-1.amazonaws.com/data.binance.vision/",
                       "https://data.binance.vision/"):
            proc = subprocess.run(["curl", "-q", "-fsS", "--retry", "2", "--retry-delay", "3",
                                   "--max-time", "60", "-o", str(target), prefix+path+suffix])
            if proc.returncode == 0:
                break
        proc.check_returncode()
        if suffix:
            code, label = target.read_text().split()
            check(code == item.sha256 and label.lstrip("*") == filename, "receipt")
        else:
            check(target.stat().st_size == item.bytes and filehash(target) == item.sha256, "byte identity")


def resume(cache, binary, output, mirrors, workers):
    verify("ORIGIN", "PATHS", "PRICE", "READER")
    cache.mkdir(parents=True, exist_ok=True)
    binary = binary.resolve(strict=True)

    def work(item):
        day, schedule = item
        target = cache/name(day, schedule)
        if target.exists():
            return
        base = "BTCUSDT-trades-"+day.date+".zip"
        found = [m for m in mirrors if (m/base).is_file() and (m/(base+".CHECKSUM")).is_file()]
        with TemporaryDirectory(dir=cache) as tmp:
            if not found:
                fetch(Path(tmp), day)
                found = [Path(tmp)]
            extract(day, schedule, target, binary, found)
        print("processed", day.date, int(day.records), flush=True)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(work, jobs()))
    run(cache, binary, output, mirrors, workers)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cache", type=Path)
    ap.add_argument("exe", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--mirror", action="append", type=Path, default=[])
    ap.add_argument("--jobs", type=int, default=2, choices=(1, 2))
    args = ap.parse_args()
    resume(args.cache, args.exe, args.output, args.mirror, args.jobs)
