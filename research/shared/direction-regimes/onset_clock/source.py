"""RG19. Read the pinned market months, preserve missing bars, and add one official mark day."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import csv
import json
import sys

import numpy as np
import pandas as pd
import market

ROOT = Path(__file__).resolve().parent
PARENT = ROOT.parent
M = 60_000
DAY = 1440*M
DAY_MARK = "2026-06-29"
DAILY_SHA = "200e2ef30a86e9f91c011dae30d864f73c8480fddecc73ea227958596f6cd11c"
PINS = "0f93f2448b8c13785e45edfbb0b3eb7fc0b29b68dac90f2948193e343c1efd1a"
START = market.utc("2021-12-01")
END = market.utc("2026-12-01")
DATES = [market.utc(str(d.date())) for d in pd.date_range("2023-12-01", "2026-12-01", freq="6MS")]
SPANS = {"primary": (DATES[0], DATES[-2]), "recent": (DATES[-2], END)}
TERMS = 8*60*M
TAGS = ["perp", "spot", "mark", "fee"]


def check(test, msg):
    if not test:
        raise ValueError(msg)


def digest(path):
    with Path(path).open("rb") as f:
        h = sha256()
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()


def dump(data, dest):
    with dest.open("x") as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)
        f.write("\n")


def save(frame, dest):
    dest.parent.mkdir(exist_ok=True, parents=True)
    opts = dict(method="gzip", compresslevel=6, mtime=0) if dest.suffix == ".gz" else None
    frame.to_csv(dest, compression=opts, float_format="%.15g", mode="x", index=False)


def exact(a, scale):
    x = np.nan_to_num(a)*scale
    check(np.isfinite(x).all() and np.max(abs(np.rint(x)-x)) < .01, "inexact unit conversion")
    return np.rint(x).astype(np.int64)


def records():
    path = PARENT/"sources.csv"
    check(digest(path) == PINS, "month pins")
    with path.open() as f:
        plan = [r for r in csv.DictReader(f) if r["tag"] in TAGS and r["month"] >= "2021-12"]
    check(len(plan) == 240, "market count")
    return plan


def acquire(cache, rec):
    tag, month = rec["tag"], rec["month"]
    p, h = market.download(cache, tag, month)
    check(rec["url"] == market.address(tag, month) and rec["sha256"] == h, "changed official file")
    return p


def day_marks(cache):
    # The June monthly file lacks all of this UTC day. Only restore the missing day
    # from a second official archive. The signal never consumes marks or funding.
    name = f"BTCUSDT-1m-{DAY_MARK}.zip"
    url = market.BASE+"futures/um/daily/markPriceKlines/BTCUSDT/1m/"+name
    p = cache/("mark-"+DAY_MARK+".zip")
    chk = p.with_suffix(".zip.CHECKSUM")
    for path, suffix in [(chk, ".CHECKSUM"), (p, "")]:
        if not path.exists():
            path.write_bytes(market.fetch(url+suffix))
    h, label = chk.read_text().split()
    check(h == DAILY_SHA == digest(p) and name == label.lstrip("*"), "daily mark pin")
    f = raw(p)
    t = market.utc(DAY_MARK)+np.arange(1440)*M
    check(np.array_equal(f[0], t) and np.array_equal(f[6], t+M-1) and (f[4]>0).all(), "daily grid")
    return t, f[4].to_numpy(), url


def raw(path):
    with ZipFile(path) as z:
        check(len(z.namelist()) == 1, "single member")
        with z.open(z.namelist()[0]) as m:
            skip = int(not m.read(1).isdigit())
    return pd.read_csv(path, header=None, skiprows=skip, float_precision="round_trip")


def prepare(cache, target):
    check(__debug__, "use standard Python assertions in the legacy decoder")
    cache.mkdir(exist_ok=True, parents=True)
    target.mkdir(exist_ok=False, parents=True)
    plan = records()
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(lambda r: acquire(cache, r), plan))
    n = (END-START)//M
    marks = np.full(n, np.nan)
    fees, totals = [], {}
    for tag in TAGS:
        if tag in ("perp", "spot"):
            a = np.lib.format.open_memmap(target/(tag+".npy"), mode="w+", shape=(n,7), dtype="<i8")
        pos = 0
        reports = [r for r in plan if r["tag"] == tag]
        for rec in reports:
            month = rec["month"]
            path = cache/f"{tag}-{month}.zip"
            x, meta = market.unpack(path, tag, month)
            check(all(str(v) == rec[k] for k,v in meta.items()), (tag, month, meta))
            step = TERMS if tag == "fee" else M
            check(np.array_equal(x[:,0], START+step*(pos+np.arange(len(x)))), "dense grid")
            q = slice(pos,pos+len(x))
            if tag == "mark":
                marks[q] = x[:,1]
            elif tag == "fee":
                t = raw(path)[0].to_numpy(np.int64)
                check(np.all(abs(t-x[:,0])<=1000), "funding time")
                fees.extend(zip(x[:,0].astype(np.int64), t, x[:,1], strict=True))
            else:
                a[q,:4] = exact(x[:,1:5], 100)
                a[q,4:6] = exact(x[:,[5,7]], 1000 if tag == "perp" else 10**8)
                f = raw(path)
                i = (f[0].to_numpy(np.int64)//meta["scale"]-int(x[0,0]))//M
                count = np.zeros(len(x), np.int64)
                count[i] = f[8].to_numpy(np.int64)
                count[~np.isfinite(x[:,1])] = 0
                a[q,6] = count
                check((count>=0).all() and np.array_equal(count>0, a[q,4]>0), "trade count")
            pos += len(x)
        check(pos == (n//480 if tag == "fee" else n), tag)
        if tag in ("perp", "spot"):
            a.flush()
            del a
        totals[tag] = {k:sum(int(r[k]) for r in reports) for k in ["rows","absent","partial","zero"]}
        print(tag, totals[tag], flush=True)
    t, close, url = day_marks(cache)
    idx = (t-START)//M
    check(np.isnan(marks[idx]).all(), "daily restoration limited to original gap")
    marks[idx] = close
    terms = pd.DataFrame(fees, columns=["boundary","event_ms","rate"])
    terms = terms.loc[terms.boundary.between(DATES[0], END, inclusive="left")].copy()
    terms["mark"] = marks[(terms.boundary.to_numpy()-START)//M - 1]
    check(terms.notna().all().all() and terms.event_ms.is_monotonic_increasing, "funding coverage")
    save(terms, target/"settlements.csv")
    dump(dict(months=len(plan), stats=totals, official_day=url, day_sha=DAILY_SHA, days_added=1,
              fee_rows=len(terms), recovered_fees=int(np.isin(terms.boundary-M,t).sum()),
              missing_marks_after=int(np.isnan(marks).sum()),
              hashes={p:digest(target/p) for p in ("perp.npy","spot.npy","settlements.csv")}),
         target/"source.json")


def load(folder, name):
    file = folder/name
    meta = json.loads((folder/"source.json").read_text())
    check(digest(file) == meta["hashes"][name], name)
    return np.load(file, mmap_mode="r") if name.endswith(".npy") else pd.read_csv(file)


if __name__ == "__main__":
    prepare(*map(Path, sys.argv[1:]))
