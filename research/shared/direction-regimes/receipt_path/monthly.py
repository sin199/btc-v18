"""Cross-check full minutes in raw trade slices against a separate official kline series."""
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import numpy as np

from .audit_source import histories
from .schedule import HERE, ROOT, verify, check, read

BASE = "https://data.binance.vision/data/futures/um/monthly/klines/BTCUSDT/1m/"
M = 60000
LABELS = ("open", "high", "low", "close", "count")


def cents(x):
    p = Decimal(x.decode())*100
    check(p == int(p) > 0, "positive cent price")
    return int(p)


def fetch(home, name, address):
    path = home/name
    if not path.exists():
        check(address.startswith(BASE) and "/" not in name, "monthly source")
        tmp = home/("."+name+".part")
        check(not tmp.exists(), "new cache or complete partial download")
        subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--proto-redir", "=https", "--retry", "3",
                        "--max-time", "160", "-o", str(tmp), address], check=True)
        tmp.rename(path)
    return path


def reference(home, wanted, counts):
    result = {}
    pins = sorted((r for r in read(ROOT/"sources.csv") if r["tag"] == "perp" and
                   "2023-12" <= r["month"] <= "2026-11"), key=lambda r: r["month"])
    check(len(pins) == 36, "monthly archive list")
    home.mkdir(exist_ok=True)
    for pin in pins:
        url = pin["url"]
        tag = "perp-"+pin["month"]+".zip"
        receipt = fetch(home, tag+".CHECKSUM", url+".CHECKSUM")
        code, official = receipt.read_text().split()
        check(url == BASE+official.lstrip("*") and code == pin["sha256"], "published digest")
        path = fetch(home, tag, url)
        check(sha256(path.read_bytes()).hexdigest() == code, "monthly bytes")
        counts["months"] += 1
        with ZipFile(path) as z, z.open(official.lstrip("*")[:-4]+".csv") as f:
            n = 0
            for raw in f:
                if raw.startswith(b"open_time,"):
                    continue
                t, other = raw.split(b",", 1)
                key = int(t)
                check(key == 1701388800000+counts["monthly_minutes"]*M, "monthly continuity")
                counts["monthly_minutes"] += 1
                n += 1
                if key in wanted:
                    v = other.split(b",")
                    check(int(v[5]) == key+59999, "kline close")
                    result[key] = tuple(map(cents, v[:4]))+(int(v[7]),)
            check(n == int(pin["rows"]), "row count")
    check(wanted == set(result), "missing candle")
    return result


def run(cache, months, dest):
    verify("LOCK", "SOURCE", "BEFORE", "MARKET", "RULES", "EXTRA")
    info = Counter()
    clocks = [int(r["d"]) for r in read(HERE/"expiry.csv")]
    intervals = defaultdict(list)
    for d in clocks:
        for j in range(-1, 35):
            intervals[d+j*M].append((d, j))
    base = reference(months, set(intervals), info)
    observed = {}
    for r, ticks in histories(cache, Counter()):
        d = int(r["d"])
        offsets = np.searchsorted(ticks[:, 0], np.arange(-1, 36)*M)
        for j, (left, right) in enumerate(zip(offsets, offsets[1:]), -1):
            t = d+j*M
            sub = ticks[left:right]
            value = (int(sub[0, 1]), int(sub[:, 2].max()), int(sub[:, 3].min()), int(sub[-1, 4]),
                     int(sub[:, 5].sum())) if len(sub) else (0, 0, 0, 0, 0)
            if t in observed:
                check(value == observed[t], "overlapping slices")
            observed[t] = value
    check(observed.keys() == base.keys(), "clock set")
    info["unique_minutes"] = len(base)
    info["slots"] = len(clocks)
    info["full_minute_uses"] = sum(map(len, intervals.values()))
    discrepancies, signals, affected = [], set(), set()
    for t in sorted(observed):
        v, m = observed[t], base[t]
        if v != m:
            flags = [field for field, a, b in zip(LABELS, v, m) if a != b]
            for field in flags:
                info["different_"+field] += 1
            for d, j in intervals[t]:
                signals.add(d)
                if j == -1 and "close" in flags:
                    affected.add(d)
                discrepancies.append(dict(d=d, minute=t, offset=j, fields="+".join(flags),
                                          **{"daily_"+label: x for label, x in zip(LABELS, v)},
                                          **{"monthly_"+label: x for label, x in zip(LABELS, m)}))
    info["mismatch_minutes"] = sum(observed[t] != base[t] for t in observed)
    info["touched_slots"] = len(signals)
    info["anchor_disagreements"] = len(affected)
    payload = dict(checks=dict(info), differences=discrepancies)
    with dest.open("x") as f:
        json.dump(payload, f, sort_keys=True, indent=2)
        f.write("\n")
    print(dict(info))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
