"""Restore pinned second arrays using one public download per distinct trading day.

This is a cache reconstruction, not a new double decode of RG14. The historical Decimal
hash is read from the immutable receipt and compared with the fresh C++ byte stream.
Use premium.suite raw from an empty cache to repeat both original decoders.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
import pandas as pd

from near.archive import check, fetch, fingerprint
from premium.calendar import records, url
from premium.files import HERE, require_files, csv, jobs
from premium.pace.recheck import inventories
from premium.replay import build
from premium.tape import read, verify as validate, key, program_ok
from spot.prints.collect import run_decoder, read as read_h, FORMAT
from spot.prints.source import partitions
from .source import ROOT, verify
from .ticks import schedule, read_day, digest


def plan():
    require_files("DATES", "RECEIPTS")
    verify("TRADES")
    program_ok()
    h, _, _ = inventories()
    slots = partitions()
    base = {r["date"]: r for r in h.to_dict("records")}
    older = {k: (v, slots["perp", k]) for k, v in base.items()}
    manifest = pd.read_csv(HERE/"tape.csv").set_index("date", drop=False).to_dict("index")
    newer = {item[0]: (manifest[item[0]], item) for item in records()}
    changed = pd.read_csv(ROOT/"trades.csv").set_index("date", drop=False).to_dict("index")
    draws = {day: (changed[day], times) for day, times, _ in schedule()}
    dates = sorted(set(older) | set(newer))
    check(len(older) == 592 and len(newer) == 1241 and len(dates) == 1351 and
          set(draws) <= set(older) and len(draws) == 41, "restore calendar")
    return [(day, older.get(day), newer.get(day), draws.get(day)) for day in dates]


def write_array(path, fn, *args, **kw):
    pending = path.with_suffix(".pending")
    with pending.open("wb") as stream:
        fn(stream, *args, **kw)
    pending.replace(path)


def one(cache, decoder, item):
    day, h, p, tick = item
    hpath = cache/"hcache"/("perp-"+day+".npy")
    ppath = cache/"tape"/(day+".npz")
    tpath = cache/"ticks"/(day+".npz")
    address = url(day)
    filename = address.rsplit("/", 1)[-1]
    is_h = h is not None
    is_p = p is not None
    old = h[0] if is_h else p[0]
    checksum = old["zip_sha256" if is_h else "sha256"]
    records_today = old["total_records" if is_h else "records"]
    size = old["bytes"]
    if is_p:
        check((p[0]["sha256"], p[0]["records"], p[0]["bytes"], p[0]["schedule"], p[1][1], p[1][2]) ==
              (checksum, records_today, size, key(p[1]), address, checksum), day+" schedule")
    if tick:
        check((tick[0]["zip_sha256"], tick[0]["url"], tick[0]["records"], tick[0]["bytes"]) ==
              (checksum, address, records_today, size), day+" tick manifest")
    ready = (not is_h or (hpath.exists() and hpath.with_suffix(".json").exists())) and (
        not is_p or ppath.exists()) and (not tick or (tpath.exists() and tpath.with_suffix(".csv").exists()))
    if not ready:
        expected, name = fetch(address+".CHECKSUM").decode().split()
        check(expected == checksum and name.lstrip("*") == filename, day+" published digest")
        with TemporaryDirectory(dir=cache) as space:
            archive = Path(space)/filename
            archive.write_bytes(fetch(address))
            check(archive.stat().st_size == size and fingerprint(archive) == checksum, day+" ZIP")
            with ZipFile(archive) as zipfile:
                csv_name = filename[:-4]+".csv"
                check(zipfile.namelist() == [csv_name], day+" ZIP member")
                if is_h:
                    with zipfile.open(csv_name) as src:
                        x, counts = run_decoder(src, decoder, "perp", day, h[1])
                    seen = ["perp", day, checksum, size, *counts, len(x), sha256(x.tobytes()).hexdigest()]
                    check(dict(zip(FORMAT, seen, strict=True)) == h[0], day+" H")
                    write_array(hpath, np.save, x, allow_pickle=False)
                    hpath.with_suffix(".json").write_text(json.dumps(h[0], sort_keys=True)+"\n")
                if is_p:
                    with zipfile.open(csv_name) as src:
                        x, counts = run_decoder(src, decoder, "perp", day, p[1][3])
                    data = p[0]
                    fields = ["records", "selected", "jumps", "jumps_overlapping", "backwards"]
                    check(list(counts) == [data[k] for k in fields], day+" P counts")
                    # Validate actual array bytes against both previously published digests.
                    validate(data, x, p[1])
                    write_array(ppath, np.savez_compressed, x=x, info=json.dumps(data, sort_keys=True))
            if tick:
                events, count, jumps = read_day(archive.read_bytes(), filename, day, tick[1])
                meta = tick[0]
                check((count, jumps, len(events), digest(events)) == (records_today, meta["id_discontinuities"],
                      meta["slice_rows"], meta["slice_sha256"]), day+" individual trades")
                write_array(tpath, np.savez_compressed, events=events)
                sidecar = tpath.with_suffix(".csv")
                if not sidecar.exists():
                    csv(pd.DataFrame([meta]), sidecar)
    if is_h:
        read_h(hpath.parent, hpath.stem, h[0])
        check(json.loads(hpath.with_suffix(".json").read_text()) == h[0], day+" H saved")
    if is_p:
        check(read(ppath.parent, p[1])[1] == p[0], day+" P saved")
    if tick:
        with np.load(tpath, allow_pickle=False) as z:
            check(digest(z["events"]) == tick[0]["slice_sha256"], day+" ticks saved")
        check(pd.read_csv(tpath.with_suffix(".csv")).to_dict("records") == [tick[0]], day+" ticks recorded")
    return dict(day=day, bytes=size, records=records_today, sha256=checksum,
                h=int(is_h), p=int(is_p), changed=int(tick is not None))


def restore(cache, target):
    cache = cache.resolve()
    check(not target.exists() and not cache.is_relative_to(ROOT.parents[3]) and
          not target.resolve().is_relative_to(ROOT.parents[3]), "external cache and new manifest required")
    for area in ["hcache", "tape", "ticks"]:
        (cache/area).mkdir(parents=True, exist_ok=True)
    calendar = plan()
    completed = []
    with TemporaryDirectory(dir=cache) as builddir:
        exe = Path(builddir)/"decode"
        build(ROOT.parent/"spot/prints/decode.cpp", exe)
        with ThreadPoolExecutor(max_workers=jobs()) as pool:
            tasks = [pool.submit(one, cache, exe, item) for item in calendar]
            try:
                for i, future in enumerate(as_completed(tasks), 1):
                    completed.append(future.result())
                    if i % 25 == 0 or i == len(tasks):
                        print(i, "/", len(tasks), sum(r["bytes"] for r in completed), "verified bytes", flush=True)
            except Exception:
                for task in tasks:
                    task.cancel()
                raise
    csv(pd.DataFrame(completed).sort_values("day"), target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    restore(args.cache, args.manifest)
