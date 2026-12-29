"""Optional, standard-library-only direct replay of a selected signal from official trade archives."""
import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import gzip
import json
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile

from .schedule import HERE, ROOT, verify, check, read, utc

URL = "https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/"


def stamp(ms):
    return datetime.fromtimestamp(ms/1000, timezone.utc).isoformat(timespec="milliseconds")


def samples():
    seen = set()
    for row in read(HERE/"lock/calls.csv"):
        name = row["window"], row["arm"]
        if name not in seen:
            seen.add(name)
            yield int(row["d"])


def get_trades(t, home, fetch):
    days = {utc(t-60000), utc(t+2109999)}
    pins = {r["date"]: r["sha256"] for r in read(HERE/"lock/days.csv")}
    trades, sources = [], []
    with tempfile.TemporaryDirectory() as tmp:
        for day in sorted(days):
            name = "BTCUSDT-trades-"+day+".zip"
            def path(file):
                if home and (home/file).is_file():
                    return home/file
                check(fetch, "supply --public or --source with both .zip and .zip.CHECKSUM")
                dest = Path(tmp)/file
                subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                                "--max-time", "150", "--retry", "2", URL+file, "-o", str(dest)], check=True)
                return dest
            md, label = path(name+".CHECKSUM").read_text().split()
            archive = path(name)
            check(pins[day] == md == sha256(archive.read_bytes()).hexdigest() and label.lstrip("*") == name,
                  "archive revision")
            sources.append(dict(url=URL+name, checksum=md))
            with ZipFile(archive) as z, z.open(name[:-4]+".csv") as f:
                for line in f:
                    if line.startswith(b"id,"):
                        continue
                    fields = line.split(b",")
                    at = int(fields[4])
                    if t-60000 <= at < t+2110000:
                        cents = Decimal(fields[1].decode("ascii"))*100
                        check(cents == int(cents) > 0, "price units")
                        trades.append((at, int(fields[0]), int(cents)))
    trades.sort()
    check(trades and len(trades) == len({item[1] for item in trades}), "trade sequence")
    return trades, sources


def calculate(t, lag, direction, trades, anchor, payments):
    at = t+lag

    def first(offset):
        return next(((when, ident, cents) for when, ident, cents in trades
                     if at+offset <= when < at+offset+10000), (0, 0, 0))

    prior = [(p-anchor)*direction for when, _, p in trades if t <= when < at-15000]
    keep = bool(prior and max(prior)*1000 < anchor)
    reverse = bool(prior and -min(prior)*1000 < anchor)
    a, xid, x = first(0)
    b, yid, y = first(1800000)
    actual = (int(y > x)-int(y < x)) if x and y else 0
    fees = [(u, pay) for u, pay in payments if a < u <= b] if x and y else []
    pay = sum((v for _, v in fees), start=Decimal(0))
    def net(cost):
        return float((10000*direction*(y-x-pay)-cost*(x+y))/x) if x and y else None
    return dict(lag_ms=lag, planned_utc=stamp(at), guard=int(keep), reverse=int(reverse), entry_ms=a,
                entry_id=xid, entry=x, end_ms=b, end_id=yid, end=y, actual=actual,
                event=fees[0][0] if fees else 0, x_correct=int(actual == direction),
                x_net7=net(7), x_net15=net(15))


def example(t, source, fetch, lag):
    record = next((r for r in read(HERE/"expiry.csv") if int(r["d"]) == t), None)
    check(record, "not a locked historical time")
    with gzip.open(HERE/"results/endpoints.csv.gz", "rt") as f:
        old = {int(r["minutes"])*60000: r for r in csv.DictReader(f) if int(r["d"]) == t}
    trades, sources = get_trades(t, source, fetch)
    a, order, px = max(item for item in trades if item[0] < t)
    check(a == int(record["anchor_ms"]) and px == int(record["anchor"]), "previous close")
    payments = [(int(r["event_ms"]), Decimal(r["mark"])*Decimal(r["rate"])*100)
                for r in read(ROOT/"onset_clock/settlements.csv")]
    clock = {}
    for ms in sorted({120000, 300000, lag}):
        got = calculate(t, ms, int(record["X"]), trades, px, payments)
        for field, expires in (("guard", "expires"), ("reverse", "reverse_expires")):
            check(got[field] == (int(record["available"]) <= ms < int(record[expires])), "expiry")
        if ms in old:
            ref = old[ms]
            for label in ("entry_ms", "entry", "end_ms", "end", "guard", "reverse", "actual", "event"):
                check(got[label] == int(ref[label]), "raw replay "+label)
            for rate in (7, 15):
                if ref["priced"] == "1":
                    expected = int(record["X"])*(float(ref["move"])-float(ref["fee"]))-rate*float(ref["turnover"])
                    check(abs(got["x_net"+str(rate)]-expected) < 1e-9, "raw replay expenses")
        clock[str(ms)] = got
    return dict(window=record["window"], arm=record["arm"], d=t, d_utc=stamp(t), X=int(record["X"]),
                anchor_ms=a, anchor=px, anchor_id=order, sources=sources, trades=len(trades), receipts=clock)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--d", type=int, help="one locked UTC decision timestamp in milliseconds")
    parser.add_argument("--lag", type=int, default=234567)
    parser.add_argument("--source", type=Path, help="read-only archive directory")
    parser.add_argument("--public", action="store_true", help="download missing public files into scratch")
    args = parser.parse_args()
    check(120000 <= args.lag <= 300000, "time outside the prespecified interval")
    verify("PINS", "LOCK", "BEFORE", "MARKET", "RULES", "METHOD")
    stamps = [args.d] if args.d is not None else list(samples())
    result = [example(t, args.source, args.public, args.lag) for t in stamps]
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    run()
