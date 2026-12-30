"""Independent read of the padded descending responses. No import from the forward parser."""
from calendar import timegm
from collections import defaultdict
from datetime import datetime
from fractions import Fraction
from hashlib import sha256
from itertools import groupby
from pathlib import Path
import csv
import gzip
import json
import sys

from .common import M, DAY, ensure, slots, verify, write_json, write_rows


def backwards(folder, h):
    lo, hi = h-1_800_000, h
    todo = [(lo-1000, hi+1000)]
    batch, log, saturated = [], [], set()
    while todo:
        a, b = todo.pop()
        packet = json.loads(gzip.decompress((folder/f"{a}_{b}.json.gz").read_bytes()), parse_float=str)
        ensure(packet["testnet"] is False and packet["usIn"] <= packet["usOut"] and
               packet["usIn"] >= (b-1)*1000, "reverse source")
        payload = packet["result"]
        rows = payload["trades"]
        ensure(isinstance(payload["has_more"], bool) and 0 <= len(rows) <= 1000, "reverse completeness")
        prev = b-1
        for item in rows:
            ensure(a <= item["timestamp"] <= prev, "reverse order")
            prev = item["timestamp"]
        again = payload["has_more"] or len(rows) == 1000
        log.append(dict(h=h, a=a, b=b, usIn=packet["usIn"], usOut=packet["usOut"],
                        returned=len(rows), split=int(again)))
        if again:
            ensure(b >= a+2, "too many trades in one millisecond")
            mid = a+max((b-a)//3, 1)
            todo.extend([(a, mid), (mid, b)])
            saturated.update(int(i["trade_id"]) for i in rows)
        else:
            batch.extend(rows)
    ids = {int(i["trade_id"]) for i in batch}
    ensure(len(ids) == len(batch) and saturated.issubset(ids), "duplicate or missing trade on a child page")
    kept = [r for r in batch if lo <= r["timestamp"] < hi]
    kept.sort(key=lambda r: (r["timestamp"], int(r["trade_id"])))
    return kept, log, len(batch)-len(kept)


def integer(v, factor=10**8):
    n = Fraction(str(v))*factor
    ensure(n.denominator == 1 and n > 0, "nonrepresentable input")
    return n.numerator


def rebuild(h, records):
    results, need, summary = {}, defaultdict(list), sha256()
    for row in records:
        key = row["timestamp"]//60_000*60_000
        need[key].append(row)
    for key in range(h-30*M, h, M):
        events = need[key]
        t = dict(h=h, start=key, n=len(events), first_ms=0, last_ms=0, first_index=0, last_index=0,
                 special=0, outside_term=0, outside_strike=0)
        sizes = {"C": [], "P": []}
        if events:
            t.update(first_ms=events[0]["timestamp"], last_ms=events[-1]["timestamp"],
                     first_index=integer(events[0]["index_price"]), last_index=integer(events[-1]["index_price"]))
        for x in events:
            ins = x["instrument_name"]
            currency, code, strike, right = ins.split("-")
            ensure(currency == "BTC" and right in sizes, "option class")
            seen = x["timestamp"]
            direction = {"buy": 1, "sell": -1}[x["direction"]]
            idx = integer(x["index_price"])
            q = integer(x["amount"], 1_000_000)
            ensure(q == integer(x.get("contracts", x["amount"]), 10**6), "contract")
            mask = sum(bit for field, bit in {"combo_trade_id": 2, "combo_id": 1, "liquidation": 32,
                            "block_rfq_id": 16, "block_trade_id": 4, "block_trade_leg_count": 8}.items()
                       if x.get(field) is not None)
            summary.update(f"{seen}|{int(x['trade_id'])}|{ins}|{x['direction']}|{q}|{idx}|{integer(x['price'])}|{mask}\n".encode())
            expires = timegm(datetime.strptime(code+" 08", "%d%b%y %H").timetuple())*1000
            if mask:
                t["special"] += 1
            elif expires > seen+30*DAY or expires < seen+DAY:
                t["outside_term"] += 1
            elif not (95*idx <= 100*integer(strike) <= 105*idx):
                t["outside_strike"] += 1
            else:
                sizes[right].append(min(q, 10**6)*direction*(1 if right == "C" else -1))
        for suffix, prefix in (("C", "call"), ("P", "put")):
            s = sizes[suffix]
            t.update({prefix+"_n": len(s), prefix+"_net": sum(s), prefix+"_sq": sum(k**2 for k in s)})
        results[key] = t
    return summary.hexdigest(), results


def run(cache, source, dest):
    verify("ORIGIN", "CAPTURE")
    with gzip.open(source/"minutes.csv.gz", "rt") as file:
        minutes = [(key, list(block)) for key, block in groupby(csv.DictReader(file), lambda r: int(r["h"]))]
    with (source/"windows.csv").open() as file:
        windows = list(csv.DictReader(file))
    ensure([t for t, _ in minutes] == [int(x["h"]) for x in windows] == slots(), "frozen slots")
    counter, log = [], []
    for (h, group), forecast in zip(minutes, windows, strict=True):
        rows, receipts, removed = backwards(cache/"desc", h)
        sha, frames = rebuild(h, rows)
        ensure(sha == forecast["sha256"] and len(rows) == int(forecast["n"]), ("window hash", h))
        expect = [{field: int(v) for field, v in record.items()} for record in group]
        ensure(expect == list(frames.values()) and len(group) == 30, ("bucket mismatch", h))
        counter.append(dict(h=h, pages=len(receipts), trimmed=removed, n=len(rows),
                            minutes=len(frames), sha256=sha))
        log.extend(receipts)
    check = dict(windows=len(counter), pages=len(log), split_pages=sum(e["split"] for e in log),
                 minutes=sum(e["minutes"] for e in counter), trimmed=sum(e["trimmed"] for e in counter),
                 trades_in_windows=sum(e["n"] for e in counter), disagreements=0)
    dest.mkdir()
    write_rows(dest/"verified.csv", counter)
    write_rows(dest/"requests.csv.gz", log)
    write_json(dest/"check.json", check)
    print(check)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
