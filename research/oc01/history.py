"""Independent OKX historical inputs. Offline replay never calls download()."""
import argparse
from datetime import timezone
from email.utils import parsedate_to_datetime
import gzip
import json
import math
from pathlib import Path
import subprocess
import time

from model import A, END, DAY, STEP, canonical, digest, need, valid

D = DAY*STEP
URL = "https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=5m&limit=288&after="


def now():
    return time.time_ns()//1_000_000


def get(cursor):
    # Stay clear of the prospective monitor's polling interval.
    while (now() % STEP < 65000 or now() % STEP > STEP-22000):
        time.sleep(1)
    url = URL+str(cursor)
    start = now()
    p = subprocess.run(["curl", "-q", "-sS", "--max-time", "20", "-w",
                        "\n%{http_code}\n%header{retry-after}", url], capture_output=True)
    raw, code, retry = p.stdout.rsplit(b"\n", 2)
    item = dict(url=url, start=start, end=now(), status=int(code), exit=p.returncode,
                retry=retry.decode("ascii", "replace"), sha256=digest(raw), size=len(raw))
    if p.returncode == 0 and code == b"200":
        item["body"] = raw.decode("utf-8")
    return item


def delay(item):
    retry = item["retry"]
    if retry.isdigit():
        return max(1, int(retry))
    if retry:
        try:
            d = parsedate_to_datetime(retry).astimezone(timezone.utc)
            return max(1, d.timestamp()-time.time()+1)
        except (TypeError, ValueError, OverflowError):
            pass
    return 60 if item["status"] == 429 else 5


def payload(item):
    if "body" not in item:
        return None
    data = item["body"].encode()
    need(len(data) == item["size"] and digest(data) == item["sha256"], "raw body mismatch")
    try:
        obj = json.loads(data)
    except ValueError:
        return None
    return obj["data"] if obj.get("code") == "0" else None


def download(cache):
    cache.mkdir(parents=True, exist_ok=True)
    for day in range(A-D, END, D):
        cursor = day+D
        while cursor > day:
            for attempt in range(4):
                path = cache/f"{day}_{cursor}_{attempt}.json"
                if not path.exists():
                    time.sleep(.45)
                    record = get(cursor)
                    with path.open("xb") as stream:
                        stream.write(canonical(record))
                item = json.loads(path.read_bytes())
                if item["status"] in (401, 403, 451):
                    raise SystemExit(f"access denied {item['status']}, stopping")
                rows = payload(item)
                if rows is not None:
                    break
                if attempt < 3:
                    time.sleep(delay(item))
            if not rows:
                print("missing", day, cursor, item["status"], flush=True)
                break
            low = min(int(r[0]) for r in rows)
            need(low < cursor, "pagination did not move")
            cursor = low
        count = (day-A)//D+2
        if count % 30 == 0 or count == 1:
            print(count, "UTC days requested", flush=True)
    print("finished", count, flush=True)


def pack(cache, path):
    body = b"".join(p.read_bytes() for p in sorted(cache.glob("*.json")))
    need(body, "no evidence")
    with path.open("xb") as f:
        f.write(gzip.compress(body, mtime=0))


def read_archive(path):
    rows, conflicts = {}, set()
    requests = errors = repeats = 0
    with gzip.open(path, "rb") as f:
        for line in f:
            item = json.loads(line)
            requests += 1
            need(item["url"].startswith(URL) and item["start"] <= item["end"], "request")
            cursor = int(item["url"][len(URL):])
            block = payload(item)
            if not block:
                errors += 1
                continue
            for r in block:
                t = int(r[0])
                need(t < cursor and t % STEP == 0 and len(r) == 9, "timestamp")
                if not A-D <= t < END:
                    continue
                if t in rows:
                    repeats += 1
                    if rows[t] != r:
                        conflicts.add(t)
                rows[t] = r
    bars = {}
    issues = []
    for t in range(A-D, END, STEP):
        r = rows.get(t)
        if r is None:
            reason = "absent"
        elif t in conflicts:
            reason = "conflict"
        else:
            o, h, l, c, units, v, quote = map(float, r[1:8])
            if r[-1] != "1":
                reason = "unconfirmed"
            elif not valid(o, h, l, c, v):
                reason = "invalid_or_zero"
            elif (not math.isclose(units*.01, v, abs_tol=1e-7, rel_tol=0)
                  or not l-.01 <= quote/v <= h+.01):
                reason = "volume_mismatch"
            else:
                bars[t] = o, h, l, c, v
                continue
        issues.append(dict(t=t, reason=reason))
    quality = dict(requests=requests, errors=errors, repeats=repeats, invalid=issues,
                   expected=(END-A)//STEP+DAY, valid=len(bars), sha256=digest(path.read_bytes()))
    return bars, quality


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("download", "pack", "inspect"))
    ap.add_argument("path", type=Path)
    ap.add_argument("--to", type=Path)
    args = ap.parse_args()
    if args.mode == "download":
        download(args.path)
    elif args.mode == "pack":
        pack(args.path, args.to)
    else:
        quality = read_archive(args.path)[1]
        print({**quality, "invalid": len(quality["invalid"])})

