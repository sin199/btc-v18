"""Public, read-only OKX candles. Existing request records are never replaced."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import threading
import time

M = 60000
DAY = 1440 * M
F = 5 * M
H = 60 * M


START = int(datetime(2020,9,10,tzinfo=timezone.utc).timestamp())*1000
TEST = START + 113*DAY
END = TEST + 336*DAY
SOURCES = {"swap": ("candles", "BTC-USDT-SWAP", 5),
           "minute": ("candles", "BTC-USDT-SWAP", 1)}
LOCK = threading.Lock()
HALT = threading.Event()
resume = 0.


def endpoint(name, cursor, count):
    typ, inst, minutes = SOURCES[name]
    bar = "1H" if minutes == 60 else f"{minutes}m"
    return (f"https://www.okx.com/api/v5/market/history-{typ}"
            f"?instId={inst}&bar={bar}&after={cursor}&limit={count}")


def wait_seconds(retry):
    if retry.isdigit():
        return int(retry)
    try:
        return parsedate_to_datetime(retry).timestamp() - time.time() + 1
    except (TypeError, ValueError, OverflowError):
        return 0


def fetch(path, url):
    global resume
    if not path.exists():
        with LOCK:
            if HALT.wait(max(0, resume-time.monotonic())):
                raise RuntimeError("read access denied")
            resume = time.monotonic() + .21
        start = time.time_ns()
        result = subprocess.run(["curl", "-q", "-sS", "--max-time", "25", "-w",
                                 "\n%{http_code}\n%header{retry-after}", url],
                                capture_output=True)
        body, status, retry = result.stdout.rsplit(b"\n", 2)
        item = dict(start_ns=start, end_ns=time.time_ns(), status=int(status),
                    url=url, exit=result.returncode, retry=retry.decode("ascii", "replace"),
                    sha256=sha256(body).hexdigest())
        if item["status"] in (401, 403, 451):
            HALT.set()
        if status == b"200":
            item["body"] = body.decode()
        with path.open("x") as f:
            f.write(json.dumps(item, separators=(",", ":")) + "\n")
        if item["retry"] or item["status"] == 429:
            with LOCK:
                delay = max(wait_seconds(item["retry"]), 60 if status == b"429" else 1)
                resume = max(resume, time.monotonic() + delay)
    r = json.loads(path.read_bytes())
    assert url == r["url"]
    if r["status"] in (401, 403, 451):
        HALT.set()
        raise RuntimeError(f"read access denied {r['status']}")
    if not r["exit"] and "body" in r:
        try:
            a = json.loads(r["body"])
            if a["code"] == "0":
                return a["data"]
        except (KeyError, ValueError):
            pass
    return None


def page(job):
    name, left, cursor, cache = job
    step = M * SOURCES[name][2]
    while cursor > left:
        url = endpoint(name, cursor, (cursor-left)//step)
        for attempt in range(4):
            file = cache/f"{name}_{left}_{cursor}_{attempt}.json"
            fresh = not file.exists()
            rows = fetch(file, url)
            if rows is not None:
                break
            if fresh and attempt < 3:
                HALT.wait(3 * (attempt+1))
        if not rows:
            print("no data", name, left, cursor, flush=True)
            return
        first = min(int(r[0]) for r in rows)
        assert left <= first < cursor
        cursor = first


def usable(r):
    try:
        if len(r)!=9 or r[-1]!="1":
            return False
        o,h,l,c,n,v,q = map(float,r[1:8])
        return (0<l<=min(o,c)<=max(o,c)<=h<float("inf")
                and all(0<x<float("inf") for x in (n,v,q)))
    except (ValueError,TypeError):
        return False


def jobs(cache):
    return [("swap",t,t+DAY,cache) for t in range(START,END,DAY)]


def minute_jobs(cache):
    valid, seen = set(), set()
    for file in sorted(cache.glob("swap_*.json")):
        item = json.loads(file.read_bytes())
        if item["exit"] or "body" not in item:
            continue
        try:
            data = json.loads(item["body"])
        except ValueError:
            continue
        if data.get("code")!="0":
            continue
        for r in data["data"]:
            t = int(r[0])
            if t in seen:
                valid.discard(t)
            elif usable(r):
                valid.add(t)
            seen.add(t)
    wanted = {t-t%(4*H) for t in range(START,END,F) if t not in valid}
    wanted.update(t+(j%6)*4*H for j,t in enumerate(range(START,END,DAY)))
    return [("minute",t,t+4*H,cache) for t in sorted(wanted)]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("cache", type=Path)
    p.add_argument("--pack", type=Path)
    a = p.parse_args()
    assert __debug__
    if a.pack:
        paths = sorted(a.cache.glob("*.json"), key=lambda f: (f.stem.split("_")[0],
                       int(f.stem.split("_")[1]), -int(f.stem.split("_")[2]), f.stem.split("_")[3]))
        assert paths
        with a.pack.open("xb") as f:
            with gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as z:
                for path in paths:
                    z.write(path.read_bytes())
    else:
        a.cache.mkdir(exist_ok=True)
        with ThreadPoolExecutor(3) as pool:
            for joblist in (jobs,minute_jobs):
                todo = joblist(a.cache)
                for n, _ in enumerate(pool.map(page, todo), 1):
                    if n % 100 == 0 or n == 1 or n == len(todo):
                        print(joblist.__name__,n,"of",len(todo),flush=True)
