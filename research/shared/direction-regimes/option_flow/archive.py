"""Build additive minute buckets from forward pages. Never retain raw trade IDs in the report."""
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import gzip
import json
import re
import sys

from .common import DAY, M, ensure, slots, verify, write_json, write_rows

FLAGS = ("combo_id", "combo_trade_id", "block_trade_id", "block_trade_leg_count",
         "block_rfq_id", "liquidation")
PRICE = 100_000_000
QTY = 1_000_000
COLUMNS = ("n", "special", "outside_term", "outside_strike",
           "call_n", "call_net", "call_sq", "put_n", "put_net", "put_sq")
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def units(x, k):
    amount = Decimal(x)*k
    ensure(amount.is_finite() and amount == amount.to_integral_value() and amount > 0,
           ("quantity or price scale", x))
    return int(amount)


@lru_cache(maxsize=8192)
def contract(name):
    m = re.fullmatch(r"BTC-([0-9]{1,2})([A-Z]{3})([0-9]{2})-([0-9]+(?:\.[0-9]+)?)-([CP])", name)
    ensure(m, ("unexpected contract", name))
    d, mon, yr, price, flag = m.groups()
    t = datetime(2000+int(yr), MONTHS.index(mon)+1, int(d), 8, tzinfo=timezone.utc)
    return int(t.timestamp())*1000, units(price, PRICE), ("call" if flag == "C" else "put")


def forward(folder, a, b, audit):
    with gzip.open(folder/f"{a}_{b}.json.gz") as stream:
        packet = json.load(stream, parse_float=Decimal)
    body = packet["result"]
    data = body["trades"]
    ensure(packet["testnet"] is False and packet["usOut"] >= packet["usIn"] >= (b-1)*1000,
           "production receipt")
    ensure(type(body["has_more"]) is bool and len(data) <= 1000, "incomplete response")
    t = [r["timestamp"] for r in data]
    ensure(t == sorted(t) and all(a <= z < b for z in t), "page bounds")
    split = body["has_more"] or len(data) == 1000
    audit.append(dict(a=a, b=b, usIn=packet["usIn"], usOut=packet["usOut"],
                      returned=len(data), split=int(split)))
    if not split:
        return data
    ensure(b-a > 1, "uncountable millisecond")
    cut = (a+b)//2
    full = forward(folder, a, cut, audit)+forward(folder, cut, b, audit)
    ensure(set(r["trade_id"] for r in data) <= set(r["trade_id"] for r in full), "split disagreement")
    return full


def normalize(row):
    t, tid = row["timestamp"], row["trade_id"]
    ensure(type(t) is int and str(tid).isdecimal() and int(tid) > 0, "trade key")
    side = row["direction"]
    ensure(side in ("buy", "sell"), "aggressor")
    amt = units(row["amount"], QTY)
    ensure(row.get("contracts", row["amount"]) == row["amount"], "BTC units")
    flags = sum(1 << k for k, flag in enumerate(FLAGS) if row.get(flag) is not None)
    return (t, int(tid), row["instrument_name"], side, amt, units(row["index_price"], PRICE),
            units(row["price"], PRICE), flags)


def blank(h, start):
    return dict(h=h, start=start, first_ms=0, last_ms=0, first_index=0, last_index=0,
                **dict.fromkeys(COLUMNS, 0))


def add(bucket, record):
    t, _, key, side, amount, index, _, mask = record
    expiry, strike, kind = contract(key)
    if not bucket["n"]:
        bucket.update(first_ms=t, first_index=index)
    bucket["last_ms"], bucket["last_index"] = t, index
    bucket["n"] += 1
    if mask:
        bucket["special"] += 1
    elif not DAY <= expiry-t <= 30*DAY:
        bucket["outside_term"] += 1
    elif 20*abs(strike-index) > index:
        bucket["outside_strike"] += 1
    else:
        sign = 1 if (side == "buy") == (kind == "call") else -1
        weight = min(QTY, amount)
        bucket[kind+"_n"] += 1
        bucket[kind+"_net"] += sign*weight
        bucket[kind+"_sq"] += weight*weight


def window(folder, h):
    lo = h-30*M
    audit = []
    raw = forward(folder, lo, h, audit)
    records = sorted(map(normalize, raw))
    ensure(len(records) == len({r[1] for r in records}), "duplicate trade")
    bars = [blank(h, u) for u in range(lo, h, M)]
    sig = sha256()
    for record in records:
        sig.update(("|".join(map(str, record))+"\n").encode("ascii"))
        add(bars[(record[0]-lo)//M], record)
    for row in bars:
        ensure(row["n"] == sum(row[k] for k in
               ("special", "outside_term", "outside_strike", "call_n", "put_n")), "accounting")
    info = dict(h=h, start=lo, n=len(raw), pages=len(audit), sha256=sig.hexdigest())
    return info, bars, [dict(h=h, **item) for item in audit]


def run(cache, out):
    verify("ORIGIN", "CAPTURE")
    receipts, minutes, archive = [], [], []
    for h in slots():
        info, bins, queries = window(cache/"asc", h)
        receipts.append(info)
        minutes.extend(bins)
        archive.extend(queries)
    stats = Counter()
    for row in minutes:
        stats.update({k: row[k] for k in COLUMNS if not k.endswith(("_net", "_sq"))})
    stats.update(windows=len(receipts), pages=len(archive), empty_windows=sum(not x["n"] for x in receipts),
                 split_pages=sum(i["split"] for i in archive), minutes=len(minutes),
                 empty_minutes=sum(not m["n"] for m in minutes))
    out.mkdir()
    write_rows(out/"windows.csv", receipts)
    write_rows(out/"minutes.csv.gz", minutes)
    write_rows(out/"requests.csv.gz", archive)
    write_json(out/"source.json", stats)
    print(stats)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
