"""Acquire one verified public archive at a time per worker. No credentials or account endpoints."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
from .schedule import HERE, M, DAY, check, read, verify

URL = "https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/"


def windows(dates, base):
    out = []
    for d in dates:
        left = max(0, d-M-base)
        right = min(DAY, d+2_110_000-base)
        if left < right:
            if out and left <= out[-1][1]:
                out[-1][1] = max(out[-1][1], right)
            else:
                out.append([left, right])
    check(out, "empty day requested")
    return out


def binary(source, name, program, base, keep, dest):
    args = [str(program.resolve()), str(base), *[str(x) for pair in keep for x in pair]]
    with ZipFile(source) as z:
        check(z.namelist() == [name], "archive member")
        with z.open(name) as f, dest.open("xb") as b:
            p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=b, stderr=subprocess.PIPE)
            try:
                for packet in iter(lambda: f.read(1 << 20), b""):
                    p.stdin.write(packet)
                p.stdin.close()
                p.stdin = None
                _, message = p.communicate(timeout=90)
                check(p.returncode == 0, (name, message.decode("ascii")[:120]))
            finally:
                if p.poll() is None:
                    p.kill()
                p.wait()
    size = 1440*3*8
    raw = dest.read_bytes()
    check(len(raw) >= size and (len(raw)-size) % 24 == 0, "binary encoding")
    result = np.frombuffer(raw[:-size], dtype="<i4").reshape((-1, 6))
    return result, sha256(raw[-size:]).hexdigest(), list(map(int, message.split()))


def alternative(archive, name, base, keep, truth):
    # Independent CSV parser, grouping engine and numeric conversion for the prespecified dates.
    import pandas as pd
    pieces = []
    with ZipFile(archive) as z, z.open(name) as stream:
        header = int(stream.peek(24).startswith(b"id,"))
        parts = pd.read_csv(stream, header=None, skiprows=header, usecols=[0, 1, 4], chunksize=250000)
        for block in parts:
            time = block[4].to_numpy(dtype=np.int64)-base
            inside = np.zeros(len(time), dtype=bool)
            for a, b in keep:
                inside |= (a <= time) & (time < b)
            if inside.any():
                pieces.append(block.loc[inside])
    check(pieces, "alternative no data")
    selected = pd.concat(pieces).sort_values([4, 0])
    cents = 100*selected[1].to_numpy(dtype=float)
    check(np.max(np.abs(cents-np.rint(cents))) < 1e-6, "cent scale")
    selected["c"] = np.rint(cents).astype(np.int64)
    grouped = selected.groupby(4)["c"].agg(["first", "max", "min", "last", "size"])
    test = np.column_stack((grouped.index.to_numpy()-base, grouped.to_numpy()))
    check(np.array_equal(test, truth), "independent CSV grouping")


def download(name, path):
    subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                    "--retry", "4", "--retry-delay", "3", "--max-time", "160",
                    "-o", str(path), URL+name], check=True)


def get_one(row, clocks, source, program, cache):
    date = row["date"]
    base = int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp())*1000
    keep = windows(clocks, base)
    name = "BTCUSDT-trades-"+date+".zip"
    member = name[:-4]+".csv"
    path = cache/(date+".npz")
    stamp = sha256((row["sha256"]+str(keep)+row["review"]+sha256(program.read_bytes()).hexdigest()
                    +sha256(Path(__file__).read_bytes()).hexdigest()).encode()).hexdigest()
    if path.exists():
        with np.load(path, allow_pickle=False) as obj:
            check(str(obj["stamp"]) == stamp and str(obj["digest"]) == sha256(obj["tape"].tobytes()).hexdigest(),
                  "cache from another build, choose a new directory")
            return int(obj["tape"].shape[0])
    with TemporaryDirectory(dir=cache) as work:
        scratch = Path(work)
        def locate(label):
            if source is not None and (source/label).is_file():
                return source/label
            download(label, scratch/label)
            return scratch/label
        receipt = locate(name+".CHECKSUM")
        digest, label = receipt.read_text().split()
        check(digest == row["sha256"] and label.lstrip("*") == name, ("revision", date))
        zip_path = locate(name)
        check(zip_path.stat().st_size == int(row["bytes"]) and sha256(zip_path.read_bytes()).hexdigest() == digest,
              ("zip", date))
        tape, minute_hash, stats = binary(zip_path, member, program, base, keep, scratch/"selected.bin")
        check(minute_hash == row["verified"] and stats[:2] == [int(row[k]) for k in ("records", "gaps")],
              ("full day", date))
        check(len(tape) and (np.diff(tape[:, 0]) > 0).all() and (tape[:, 5] > 0).all(), ("tape", date))
        if int(row["review"]):
            alternative(zip_path, member, base, keep, tape)
        np.savez_compressed(scratch/"ready.npz", tape=tape, base=base, bounds=np.array(keep),
                            stamp=stamp, digest=sha256(tape.tobytes()).hexdigest(),
                            gaps=stats[2], raw=digest, checked=minute_hash, review=int(row["review"]))
        os.link(scratch/"ready.npz", path)
        return len(tape)


def run(args):
    verify("PINS", "LOCK")
    check(sys.byteorder == "little", "little endian decoder")
    check(1 <= args.jobs <= 4, "limited parallel reads")
    args.cache.mkdir(parents=True, exist_ok=True)
    days = list(read(HERE/"lock/days.csv"))
    if args.day:
        days = [r for r in days if r["date"] in args.day]
        check(len(days) == len(set(args.day)), "non-study day")
    clocks = [int(r["d"]) for r in read(HERE/"lock/calls.csv")]
    failures = []
    total = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs = {pool.submit(get_one, r, clocks, args.source, args.program, args.cache): r["date"] for r in days}
        for i, job in enumerate(as_completed(jobs), 1):
            try:
                total += job.result()
            except Exception as exc:
                failures.append(jobs[job])
                print("unavailable", jobs[job], type(exc).__name__, str(exc)[:160], flush=True)
                if len(failures) >= 6:
                    for remaining in jobs:
                        remaining.cancel()
                    break
            if i % 10 == 0 or i == len(jobs):
                print("finished", i, "of", len(jobs), "failed", len(failures), "millisecond buckets", total, flush=True)
    check(not failures, ("incomplete", failures))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("program", type=Path)
    cli.add_argument("cache", type=Path)
    cli.add_argument("--source", type=Path)
    cli.add_argument("--jobs", type=int, default=2)
    cli.add_argument("--day", nargs="+")
    run(cli.parse_args())
