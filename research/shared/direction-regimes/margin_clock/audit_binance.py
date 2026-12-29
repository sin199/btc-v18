"""Independent archive reader. Rebuild every Binance feature unit and check funding via Decimal."""
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import csv
import json
import sys

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
S = 1638316800000
E = 1796083200000
TEST = 1701388800000
M = 60000


def require(test, problem):
    if not test:
        raise ValueError(problem)


def units(x, multiplier):
    v = Decimal(x.decode()) * multiplier
    require(int(v) == v, ("precision", x))
    return int(v)


def read(folder, key, expected):
    path = folder/(key + ".zip")
    tag, label = key.split("-", 1)
    name = "BTCUSDT-" + ("fundingRate" if tag == "fee" else "1m") + "-" + label
    stored, file = (folder/(key + ".zip.CHECKSUM")).read_text().split()
    require(stored == expected == sha256(path.read_bytes()).hexdigest(), key)
    require(file.lstrip("*") == name+".zip", name)
    with ZipFile(path) as z:
        require(z.namelist() == [name+".csv"], "archive member")
        with z.open(name+".csv") as stream:
            for j, line in enumerate(stream):
                if j == 0 and line.startswith((b"open_time,", b"calc_time,")):
                    continue
                yield line.rstrip().split(b",")


def run(cache, inputs, output):
    with (ROOT/"sources.csv").open() as f:
        pins = {r["tag"]+"-"+r["month"]: r["sha256"] for r in csv.DictReader(f)
                if r["month"] >= "2021-12" and r["tag"] in ("perp", "mark", "fee")}
    require(len(pins) == 180, "keys")
    pins["mark-2026-06-29"] = json.loads((ROOT/"onset_clock/months.json").read_text())["day_sha"]
    p = np.load(inputs/"perp.npy", mmap_mode="r", allow_pickle=False)
    require(p.shape == ((E-S)//M, 7), "grid")
    i = 0
    fees, marks = {}, {}
    for key, pin in sorted(pins.items()):
        tag = key.split("-")[0]
        rows = []
        for fields in read(cache, key, pin):
            t = int(fields[0])
            if tag == "fee":
                k = round(t/(480*M)) * 480*M
                require(fields[1] == b"8" and k not in fees and abs(t-k) <= 1000, "fee time")
                fees[k] = (t, Decimal(fields[2].decode()))
            elif tag == "mark":
                if (t+M) % (480*M) == 0:
                    require(t+M not in marks and int(fields[6]) == t+M-1, "ambiguous mark")
                    marks[t+M] = Decimal(fields[4].decode())
            else:
                require(int(fields[6])+1 == t+M and t == S+(i+len(rows))*M, "candle clock")
                o, h, low, c = [units(x, 100) for x in fields[1:5]]
                volume, buy = [units(fields[j], 1000) for j in (5, 9)]
                require(0 <= buy <= volume and 0 < low <= min(o, c) <= max(o, c) <= h, "candle")
                rows.append([o, h, low, c, volume, buy, int(fields[8])])
        if rows:
            end = i+len(rows)
            require(np.array_equal(p[i:end], np.asarray(rows, dtype=np.int64)), key)
            i = end
    require(i == len(p), "all price bars")
    with (ROOT/"onset_clock/settlements.csv").open() as f:
        tagged = list(csv.DictReader(f))
    expected = list(range(TEST, E, 480*M))
    require([int(r["boundary"]) for r in tagged] == expected, "every event")
    for r, k in zip(tagged, expected, strict=True):
        require(fees[k] == (int(r["event_ms"]), Decimal(r["rate"])) and
                marks[k] == Decimal(r["mark"]), ("mark or rate", k))
    # Verify source alignment, not score consistency, before the decisions are frozen.
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        values = np.asarray(z["price"], dtype=np.int64)
        delays = z["delay"]
        counts = z["count"]
        flags = z["suspect"]
    test = p[(TEST-S)//M:]
    differs = (values != test[:, 0]) & ((counts > 0) | (test[:, 6] > 0))
    mismatch = differs | (counts != test[:, 6])
    require(len(values) == len(test) and np.array_equal(flags, mismatch), "minute exceptions")
    require(np.array_equal(delays == 60000, counts == 0), "empty sentinel")
    with (ROOT/"index_gap/rank-days.csv").open() as f:
        days = list(csv.DictReader(f))
    require(len(days)*1440 == len(values), "dated daily grid")
    for j, day in enumerate(days):
        start = TEST+j*1440*M
        require(day["date"] == datetime.fromtimestamp(start//1000, timezone.utc).date().isoformat(), "date")
        section = slice(j*1440, (j+1)*1440)
        time = np.where(counts[section] > 0, start+np.arange(1440)*M+delays[section], 0)
        grid = np.column_stack([time, values[section], counts[section]]).astype("<i8")
        require(sha256(grid.tobytes()).hexdigest() == day["verified"], "trade day")
    summary = dict(archives=len(pins), checked_klines=i, checked_columns=7,
                   no_volume=int((p[:, 4] == 0).sum()), settlements=len(expected),
                   off_boundary=sum(fees[k][0] != k for k in expected),
                   public_trade_day_digests=len(days), public_trade_minutes=len(values),
                   flagged=int(mismatch.sum()), open_difference=int(differs.sum()),
                   count_difference=int((counts != test[:, 6]).sum()),
                   empty=int((counts == 0).sum()), late=int(((delays >= 10000) & (counts > 0)).sum()),
                   errors=0)
    with output.open("x") as f:
        json.dump(summary, f, indent=2, sort_keys=True)
        f.write("\n")
    print(summary)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
