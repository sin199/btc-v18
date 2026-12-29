"""Re-read selected BTCUSDT public trading days directly. No order or account endpoints."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys
import csv
from zipfile import ZipFile

import numpy as np
import pandas as pd

from .common import (M, PRIMARY, HERE, OLD, save, write_json, old_calendar, verify,
                     filehash, check)

BASE = "https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/"


def select(calls):
    main = calls[calls.age == 5].sort_values("d")
    first = main.drop_duplicates(["month", "arm"])
    refs = []
    for r in first.itertuples(index=False):
        for w in (2, 5):
            for h in (0, 30):
                q = int(r.d)+(w+h)*M
                day = datetime.fromtimestamp(q//1000, timezone.utc).date().isoformat()
                refs.append(dict(arm=r.arm, month=r.month, d=r.d, wait=w, offset=h, date=day, planned=q))
    return pd.DataFrame(refs)


def get(url):
    check(url.startswith(BASE), "expected public archive URL")
    return subprocess.check_output(["curl", "-q", "-fsSL", "--max-time", "150",
                                    "--retry", "4", "--retry-delay", "3", url])


def download(record, cache):
    name = "BTCUSDT-trades-"+record["date"]+".zip"
    link = BASE+name
    check(record["url"] == link, "source url")
    receipt = cache/(name+".CHECKSUM")
    data = cache/name
    if not receipt.exists():
        receipt.write_bytes(get(link+".CHECKSUM"))
    code, expected = receipt.read_text().split()
    check(expected.lstrip("*") == name and code == record["sha256"], "official revision")
    if not data.exists():
        blob = get(link)
        check(sha256(blob).hexdigest() == code, "public archive")
        data.write_bytes(blob)
    check(filehash(data) == code, "daily source")
    return data


def parse(path, origin, checks, compiled):
    # Bind each output to both the original official digest and the low-level decoder.
    stamp = sha256((filehash(path)+filehash(compiled)+str(origin)).encode()).hexdigest()
    target = checks/(stamp+".csv")
    if not target.exists():
        with ZipFile(path) as z:
            check(z.namelist() == [path.stem+".csv"], "zip member")
            with z.open(path.stem+".csv") as f:
                process = subprocess.Popen([str(compiled.resolve()), str(origin)], stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE)
                try:
                    for chunk in iter(lambda: f.read(2**20), b""):
                        process.stdin.write(chunk)
                    process.stdin.close()
                    process.stdin = None
                    raw, _ = process.communicate(timeout=60)
                    check(process.returncode == 0, "invalid raw trade day")
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
        target.write_bytes(raw)
    frame = pd.read_csv(target)
    check(len(frame) == 1440 and frame.minute.to_list() == list(range(1440)), "grid")
    return frame


def day(row, cache, compiler, checks, market, old):
    dt = datetime.fromisoformat(row["date"]).replace(tzinfo=timezone.utc)
    origin = int(dt.timestamp())*1000
    path = download(row, cache)
    data = parse(path, origin, checks, compiler)
    j = (origin-PRIMARY)//M
    key = slice(j, j+1440)
    for name in ("delay", "price", "count"):
        check(np.array_equal(market[name][key], data[name].to_numpy()), (row["date"], name))
    raw_t = origin+data.minute.to_numpy()*M+data.delay.to_numpy()
    a = np.column_stack((np.where(data["count"] > 0, raw_t, 0), data.price, data["count"])).astype("<i8")
    checksum = sha256(a.tobytes()).hexdigest()
    check(old["verified"] == checksum and int(old["records"]) == int(a[:, 2].sum()), "reference grid")
    receipt = dict(date=row["date"], sha256=row["sha256"], url=row["url"],
                   bytes=path.stat().st_size, records=int(a[:, 2].sum()), minute_digest=checksum)
    return receipt, data


def run(cache, compiler, checks, out=None):
    verify("INPUTS", "DESIGN")
    if out is None:
        # Preflight only the known reference dates without any direction outcome.
        old = old_calendar()
        old["month"] = pd.to_datetime(old.d, unit="ms").dt.strftime("%Y-%m")
        roster = old.assign(arm="P", age=5)
    else:
        verify("CONFIRM", "RECEIPTS", "FORECAST")
        roster = pd.read_csv(HERE/"locked/calls.csv")
    dates = select(roster)
    with (OLD/"rank-lock/days.csv").open() as f:
        records = [r for r in csv.DictReader(f) if r["date"] in set(dates.date)]
    with (OLD/"rank-days.csv").open() as f:
        prior = {r["date"]: r for r in csv.DictReader(f)}
    with np.load(OLD/"rank-market/first.npz", allow_pickle=False) as z:
        market = dict(z)
    check(len(records) == dates.date.nunique(), "date coverage")
    checks.mkdir(exist_ok=True, parents=True)
    cache.mkdir(exist_ok=True, parents=True)
    def task(r):
        return day(r, cache, compiler, checks, market, prior[r["date"]])
    receipts = []
    days = {}
    with ThreadPoolExecutor(max_workers=3) as executor:
        for record, data in executor.map(task, records):
            receipts.append(record)
            days[record["date"]] = data
            if len(receipts) % 10 == 0:
                print("verified days", len(receipts), flush=True)
    if out is None:
        print("prior dates verified", len(days))
        return
    ledger = pd.read_csv(HERE/"observations/ledger.csv.gz").query("age == 5").set_index(["arm", "d", "wait"])
    verified = []
    for r in dates.itertuples(index=False):
        a = days[r.date].iloc[(r.planned//M) % 1440]
        value = int(a.price) if a.delay < 10000 else 0
        tick = int(r.planned+a.delay) if value else 0
        row = ledger.loc[(r.arm, r.d, r.wait)]
        if r.offset:
            original = (row.end_ms, row.end)
        else:
            original = (row.entry_ms, row.price)
        check(original == (tick, value), ("sample mismatch", r.d, r.wait))
        verified.append(dict(id=int(a.trade_id), first_ms=tick, cents=value))
    sample = pd.concat([dates, pd.DataFrame(verified)], axis=1)
    report = dict(month_arm=sample[["month", "arm"]].drop_duplicates().shape[0],
                  days=len(receipts), endpoints=len(sample),
                  checked_minutes=1440*len(receipts), bytes=sum(r["bytes"] for r in receipts),
                  trades=sum(r["records"] for r in receipts),
                  absent=int((sample.cents == 0).sum()), mismatches=0)
    out.mkdir()
    save(sample, out/"prices.csv")
    save(pd.DataFrame(receipts), out/"days.csv")
    write_json(out/"check.json", report)
    print(report)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
