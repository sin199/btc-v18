"""Rate-limited, anonymous public trade retrieval. Cache raw responses outside git only."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
import gzip
import json
import subprocess
import time

from .common import HERE, M, ensure, slots, verify

URL = "https://history.deribit.com/api/v2/public/get_last_trades_by_currency_and_time"
CAP = 1000
guard = Lock()
next_time = 0.0


def throttle():
    global next_time
    with guard:
        wait = next_time-time.monotonic()
        if wait > 0:
            time.sleep(wait)
        next_time = time.monotonic()+0.48


def request(a, b, order):
    # Both time arguments are inclusive at this endpoint. All internal bounds are [a,b).
    query = f"?currency=BTC&kind=option&start_timestamp={a}&end_timestamp={b-1}&count={CAP}&sorting={order}"
    for retry in range(6):
        throttle()
        ans = subprocess.run(["curl", "-q", "-sS", "--compressed", "--connect-timeout", "10",
                              "--max-time", "35", "--write-out", "\n%{http_code}", URL+query],
                             capture_output=True, check=False)
        payload, _, status = ans.stdout.rpartition(b"\n")
        try:
            r = json.loads(payload)
        except (ValueError, UnicodeError):
            r = {}
        if not ans.returncode and status == b"200" and "result" in r:
            return payload, r
        code = (r.get("error") or {}).get("code", -1) if isinstance(r, dict) else -1
        print("retry", a, b, order, retry+1, status.decode()[:3], ans.returncode, code, flush=True)
        ensure(status not in (b"401", b"403"), "restricted endpoint")
        if retry < 5:
            time.sleep((20 if status == b"429" or code == 10028 else 1.5)*2**retry)
    raise OSError((order, a, b, "public API unavailable"))


def page(folder, a, b, order):
    path = folder/f"{a}_{b}.json.gz"
    if path.is_file():
        with gzip.open(path) as stream:
            r = json.load(stream)
    else:
        buf, r = request(a, b, order)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(gzip.compress(buf, compresslevel=3, mtime=0))
        tmp.replace(path)
    ensure(r.get("testnet") is False and r["usOut"] >= r["usIn"] >= (b-1)*1000, "origin")
    x = r["result"]
    block = x["trades"]
    ensure(isinstance(x["has_more"], bool) and len(block) <= CAP, "page size")
    stamps = [z["timestamp"] for z in block]
    ensure(all(a <= t < b for t in stamps) and stamps == sorted(stamps, reverse=order == "desc"),
           ("out of order", path.name))
    if x["has_more"] or len(block) == CAP:
        ensure(b-a > 1, ("saturated millisecond", a))
        cut = a + max(1, (b-a)//(2 if order == "asc" else 3))
        left = page(folder, a, cut, order)
        right = page(folder, cut, b, order)
        return left[0]+right[0], 1+left[1]+right[1]
    return len(block), 1


def run(cache, order, lo, hi):
    verify("ORIGIN")
    ensure(not cache.resolve().is_relative_to(HERE.parents[3]), "cache must be outside checkout")
    target = cache/order
    target.mkdir(parents=True, exist_ok=True)
    items = slots()[lo:hi]
    if order == "desc":
        items.reverse()

    def one(h):
        # The reverse pass has separate query keys, endpoints and, if necessary, page splits.
        pad = 0 if order == "asc" else 1000
        return page(target, h-30*M-pad, h+pad, order)

    total = calls = failures = 0
    with ThreadPoolExecutor(2) as pool:
        for i in range(0, len(items), 10):
            pending = [(h, pool.submit(one, h)) for h in items[i:i+10]]
            for h, f in pending:
                try:
                    n, m = f.result()
                    total += n
                    calls += m
                except OSError:
                    print("missing", order, h, flush=True)
                    failures += 1
                    ensure(failures <= 3, "repeated HTTP failure")
            if i % 50 == 0 or i+10 >= len(items):
                print(order, min(i+10, len(items)), "/", len(items), "raw rows incl. padding",
                      total, "pages", calls, "unresolved", failures, flush=True)
    ensure(failures == 0, "missing pages, rerun after checking availability")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("cache", type=Path)
    parser.add_argument("order", choices=["asc", "desc"])
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--stop", type=int, default=1246)
    args = parser.parse_args()
    ensure(0 <= args.start < args.stop <= 1246, "invalid slice")
    run(args.cache, args.order, args.start, args.stop)
