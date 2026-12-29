"""Post-result source triage of flagged endpoint minutes. Never substitute a quote or a score."""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
import sys
from zipfile import ZipFile

from .common import HERE, OLD, ROOT, M, verify, write_json, check, filehash
from .example import day
from .offline import rows
from .raw_days import download


def investigate(cache, target):
    verify("INPUTS", "RECEIPTS")
    points = defaultdict(set)
    rows_flagged = []
    for line in rows(HERE/"observations/ledger.csv.gz"):
        if line["suspect"] != "1":
            continue
        recv = int(line["received"])
        rows_flagged.append(line)
        for t in (recv, recv+30*M):
            points[day(t)].add(t)
    daily = {r["date"]: r for r in rows(OLD/"rank-lock/days.csv")}
    monthly = {r["month"]: r for r in rows(ROOT/"sources.csv") if r["tag"] == "perp"}
    details = {}
    sources = []
    for date in sorted(points):
        rec = daily[date]
        file = download(rec, cache/"daily")
        hits = defaultdict(list)
        count = 0
        prev = 0
        stamp = 0
        with ZipFile(file) as z, z.open(file.stem+".csv") as f:
            for row in f:
                if row.startswith(b"id,"):
                    continue
                ident, price, _, _, time, _ = row.split(b",")
                t = int(time)
                check(int(ident) > prev and t >= stamp, "trade order")
                count += 1
                prev, stamp = int(ident), t
                start = t-t % M
                if start in points[date]:
                    hits[start].append((t, prev, int(Decimal(price.decode())*100)))
        month = date[:7]
        bars = cache/"months"/("perp-"+month+".zip")
        check(filehash(bars) == monthly[month]["sha256"], "monthly checksum")
        sources.append(dict(date=date, total_daily_trades=count, trade_url=rec["url"],
                            trade_zip=rec["sha256"], kline_url=monthly[month]["url"],
                            kline_zip=monthly[month]["sha256"]))
        with ZipFile(bars) as z, z.open("BTCUSDT-1m-"+month+".csv") as f:
            for raw in f:
                if raw.startswith(b"open_time,"):
                    continue
                fields = raw.split(b",")
                t = int(fields[0])
                if t not in points[date]:
                    continue
                times = hits[t]
                first, trade_id, value = times[0]
                opening = Decimal(fields[1].decode())*100
                high = Decimal(fields[2].decode())*100
                low = Decimal(fields[3].decode())*100
                check(first < t+10000 and opening == int(opening), "first trade and precision")
                details[t] = dict(minute=t, first_ms=first, trade_id=trade_id,
                                  trade_price=value, trade_count=len(times),
                                  kline_price=int(opening), kline_count=int(fields[8]),
                                  high_matches=max(x[2] for x in times) == high,
                                  low_matches=min(x[2] for x in times) == low)
    comparisons = []
    for row in rows_flagged:
        entry = int(row["received"])
        a, b = details[entry], details[entry+30*M]
        for label, val in [("entry_ms", a["first_ms"]), ("end_ms", b["first_ms"]),
                           ("price", a["trade_price"]), ("end", b["trade_price"])]:
            check(int(row[label]) == val, label)
        diff = b["kline_price"]-a["kline_price"]
        comparisons.append(dict(arm=row["arm"], age=int(row["age"]), d=int(row["d"]),
                                wait=int(row["wait"]), tape_side=int(row["actual"]),
                                candle_side=int(diff > 0)-int(diff < 0)))
    result = dict(flagged=len(rows_flagged), archives=sources, observations=list(details.values()),
                  comparisons=comparisons)
    write_json(target, result)
    print(result)


if __name__ == "__main__":
    investigate(*map(Path, sys.argv[1:]))
