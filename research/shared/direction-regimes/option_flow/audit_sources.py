"""Independent checks of page partitions, padded windows, overlaps and last usable trade age."""
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import json
import sys

from .common import HERE, M, ensure, verify, write_json
from .portable import table
from .reverse import backwards, integer


def check_partitions(folder, pad):
    parts = defaultdict(dict)
    for p in table(folder/"requests.csv.gz"):
        h, a, b, u, v, size, bisect = map(int, p.values())
        ensure(u <= v and u >= b*1000-1000 and a < b and size <= 1000, "invalid query")
        ensure((a, b) not in parts[h], "repeated range")
        parts[h][a, b] = size, bisect
    sums = {}
    for h, batch in parts.items():
        count = 0
        stack = [(h-30*M-pad, h+pad)]
        while stack:
            a, b = stack.pop()
            n, internal = batch.pop((a, b))
            if internal:
                step = max(1, (b-a)//(3 if pad else 2))
                stack += [(a, a+step), (a+step, b)]
            else:
                ensure(n < 1000, "unresolved page")
                count += n
        ensure(not batch, "extra query")
        sums[h] = count
    return sums


def accepted(r):
    deny = ("liquidation", "block_trade_leg_count", "block_rfq_id", "combo_id", "combo_trade_id",
            "block_trade_id")
    if any(r.get(tag) is not None for tag in deny):
        return False
    _, expiry, strike, _ = r["instrument_name"].split("-")
    price = integer(r["index_price"])
    if abs(integer(strike)-price)*20 > price:
        return False
    when = datetime.strptime(expiry, "%d%b%y").replace(hour=8, tzinfo=timezone.utc)
    return 86_400_000 <= round(when.timestamp())*1000-r["timestamp"] <= 2_592_000_000


def run(cache, out):
    verify("ORIGIN", "ASC", "DATA")
    a = check_partitions(HERE/"source", 0)
    b = check_partitions(HERE/"reverse", 1000)
    positive = {int(x["h"]): x for x in table(HERE/"source/windows.csv")}
    negative = {int(x["h"]): x for x in table(HERE/"reverse/verified.csv")}
    ages = {int(x["h"]): x for x in table(HERE/"coverage/ages.csv.gz")}
    ensure(a.keys() == b.keys() == ages.keys() == positive.keys() == negative.keys() and len(a) == 1246,
           "partial coverage")
    unique = set()
    eligible = set()
    padding = 0
    for h, n in a.items():
        x, y = positive[h], negative[h]
        ticks, _, k = backwards(cache/"desc", h)
        ensure(len(ticks) == n == b[h]-k == int(x["n"]) == int(y["n"]) and x["sha256"] == y["sha256"] and
               int(y["trimmed"]) == k, "readback")
        padding += k
        latest_raw = latest_ok = raw = valid = calls = 0
        for r in ticks:
            token, point = r["trade_id"], r["timestamp"]
            ok = accepted(r)
            unique.add(token)
            if ok:
                eligible.add(token)
            if point >= h-900000:
                latest_raw = max(latest_raw, point)
                raw += 1
                if ok:
                    latest_ok = max(latest_ok, point)
                    valid += 1
                    calls += r["instrument_name"].endswith("-C")
        row = ages[h]
        ensure((raw, valid, calls, valid-calls) == tuple(int(row[j]) for j in ("raw", "accepted", "calls", "puts")),
               "15 minute count")
        for key, mark in [("raw", latest_raw), ("ok", latest_ok)]:
            ensure(row["age_"+key+"_ms"] == (str(60000+h-mark) if mark else ""), "trade age")
    total = json.loads((HERE/"coverage/unique.json").read_text())
    ensure(len(unique) == total["n"] and len(eligible) == total["call_n"]+total["put_n"], "unique trades")
    result = dict(events=len(a), raw=len(unique), eligible=len(eligible), excluded_padding=padding,
                  age_checks=2*len(a), errors=0)
    write_json(out, result)
    print(result)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
