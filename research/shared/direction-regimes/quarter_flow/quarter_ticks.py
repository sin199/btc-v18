"""Compare a fixed list of quarterly archives to two independent complete trade aggregators."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import argparse
import json
import subprocess

import numpy as np
import pandas as pd

from margin_clock.common import M, check, save, filehash
from .flow import HERE, verify
from .source import schedule, bounds, read_pins, BAD

ORIGINS = ["https://s3.ap-northeast-1.amazonaws.com/data.binance.vision/", "https://data.binance.vision/"]


def key(job):
    return "data/futures/{}/monthly/trades/{}/{}-trades-{}.zip".format(
        job.market, job.symbol, job.symbol, job.month.strftime("%Y-%m"))


def archive(tmp, samples, job):
    rel = key(job)
    name = rel.split("/")[-1]
    for path in samples:
        if all((path/(name+s)).is_file() for s in ("", ".CHECKSUM")):
            return path/name
    for s in (".CHECKSUM", ""):
        for domain in ORIGINS:
            p = subprocess.run(["curl", "-q", "-fsS", "-w", "%{http_code}", "--max-time", "80",
                "--retry", "2", "--retry-delay", "2", "-o", str(tmp/(name+s)), domain+rel+s],
                capture_output=True)
            if not p.returncode:
                break
        check(p.returncode == 0 and p.stdout.endswith(b"200"), (name+s, p.stderr[:150]))
    return tmp/name


def aggregate(path, exe, a, n, factor):
    csv_name = path.stem+".csv"
    with ZipFile(path) as z:
        check(z.namelist() == [csv_name] and z.infolist()[0].file_size < 1500000000, csv_name)
        with z.open(csv_name) as src:
            header = int(src.read(3) == b"id,")
        alt = np.zeros((n, 4), dtype="<i8")
        previous_id = previous_time = -1
        gaps = 0
        with z.open(csv_name) as src:
            for pack in pd.read_csv(src, header=None, usecols=[0, 2, 4, 5], skiprows=header,
                                    chunksize=160000, float_precision="round_trip"):
                ids, qty, stamp, maker = [pack[k].to_numpy() for k in [0, 2, 4, 5]]
                v = np.rint(qty*factor).astype(np.int64)
                check(maker.dtype == bool and np.array_equal(v/factor, qty) and (v > 0).all(), "units")
                check(np.issubdtype(ids.dtype, np.integer) and np.issubdtype(stamp.dtype, np.integer)
                      and (np.diff(ids) > 0).all() and ids[0] > previous_id
                      and (np.diff(stamp) >= 0).all() and stamp[0] >= previous_time, "order")
                gaps += int((np.diff(ids) != 1).sum())+int(previous_id >= 0 and previous_id+1 != ids[0])
                previous_id, previous_time = int(ids[-1]), int(stamp[-1])
                i = (stamp-a)//M
                check(i[0] >= 0 and i[-1] < n, "time")
                start = np.r_[0, np.flatnonzero(np.diff(i))+1]
                dest = i[start]
                last = np.r_[start[1:]-1, len(i)-1]
                alt[dest, 0] += np.add.reduceat(v, start)
                alt[dest, 1] += np.add.reduceat(v*(~maker), start)
                alt[dest, 2] += last+1-start
                alt[dest, 3] = stamp[last]
    with subprocess.Popen(["unzip", "-p", str(path)], stdout=subprocess.PIPE) as unzip:
        try:
            reply = subprocess.run([str(exe), str(a), str(n), str(factor)], stdin=unzip.stdout,
                                   check=True, capture_output=True)
        finally:
            unzip.stdout.close()
        check(unzip.wait() == 0, "zip CRC")
    basic = pd.read_csv(BytesIO(reply.stdout), header=None, dtype=np.int64).to_numpy()
    check(np.array_equal(alt, basic), ("independent ticks", path.name))
    return alt, gaps


def minute_check(folder, job, pin, n, factor, a):
    f = folder/job.name
    check(filehash(f) == pin["sha256"], job.name)
    with ZipFile(f) as z:
        raw = z.read(job.name[:-4]+".csv")
    x = pd.read_csv(BytesIO(raw), header=None, skiprows=int(raw.startswith(b"open_time,")),
                    usecols=[0, 5, 8, 9], float_precision="round_trip")
    values = np.full((n, 3), BAD, dtype="<i8")
    values[(x[0].to_numpy()-a)//M] = np.column_stack(
        (np.rint(factor*x[5]), np.rint(factor*x[9]), x[8])).astype(np.int64)
    return values


def paths(cache, job):
    return cache/(key(job).split("/")[-1][:-4]+".npz")


def read_cache(cache, job):
    with np.load(paths(cache, job), allow_pickle=False) as z:
        table, note = z["table"], json.loads(z["note"].item())
    check(sha256(table.tobytes()).hexdigest() == note["minute_sha256"]
          and note["key"] == key(job) and note["reader"] == filehash(HERE/"TICKS.sha256"), "cached ticks")
    return table, note


def run(folder, cache, exe, output, samples, discover, workers):
    verify("INPUT", "TICKS")
    pins = read_pins(HERE/"inputs/quarters.csv")
    jobs = [j for j in schedule() if pins[j.url]["status"] == "OK"]
    frozen = None if discover else pd.read_csv(HERE/"raw/archive.csv").set_index("key")
    cache.mkdir(exist_ok=True)
    exe = exe.resolve(strict=True)

    def one(job):
        a, b = bounds(job)
        n = (b-a)//M
        factor = 1 if job.market == "cm" else 1000
        path = paths(cache, job)
        if not path.exists():
            with TemporaryDirectory(dir=cache) as name:
                tmp = Path(name)
                src = archive(tmp, samples, job)
                expected, origin = Path(str(src)+".CHECKSUM").read_text().split()
                check(origin.lstrip("*") == src.name and expected == filehash(src), src.name)
                if frozen is not None:
                    check(expected == frozen.loc[key(job), "sha256"], ("archive update", src.name))
                data, gaps = aggregate(src, exe, a, n, factor)
                meta = dict(key=key(job), sha256=expected, bytes=src.stat().st_size, gaps=gaps,
                            reader=filehash(HERE/"TICKS.sha256"), minute_sha256=sha256(data.tobytes()).hexdigest())
                np.savez_compressed(tmp/"ready.npz", table=data, note=json.dumps(meta, sort_keys=True))
                (tmp/"ready.npz").replace(path)
        trades, facts = read_cache(cache, job)
        if frozen is not None:
            check(frozen.loc[key(job), "sha256"] == facts["sha256"], job.name)
        lines = minute_check(folder, job, pins[job.url], n, factor, a)
        present = lines[:, 0] != BAD
        unequal = (trades[:, :3] != lines).any(axis=1)
        differences = present & unequal
        missing = ~present & (trades[:, 2] > 0)
        z = (2*trades[:, 1]-trades[:, 0]) != (2*np.where(present, lines[:, 1], 0)-np.where(present, lines[:, 0], 0))
        facts.update(venue=job.market, symbol=job.symbol, month=job.month.strftime("%Y-%m"),
                     minutes=n, candles=int(present.sum()), trades=int(trades[:, 2].sum()),
                     count_errors=int(((trades[:, 2] != lines[:, 2]) & present).sum()),
                     volume_errors=int(((trades[:, 0] != lines[:, 0]) & present).sum()),
                     buy_errors=int(((trades[:, 1] != lines[:, 1]) & present).sum()),
                     different=int(differences.sum()), net_changed=int((present & z).sum()),
                     missing_with_trades=int(missing.sum()))
        delta = [dict(symbol=job.symbol, start=a+M*int(i), minute=job.name,
                      reported=int(present[i]), total=int(lines[i, 0]) if present[i] else -1,
                      buy=int(lines[i, 1]) if present[i] else -1, count=int(lines[i, 2]) if present[i] else -1,
                      raw_total=trades[i, 0], raw_buy=trades[i, 1], raw_count=trades[i, 2],
                      last=trades[i, 3]) for i in np.flatnonzero(differences | missing)]
        print(job.name, facts["trades"], len(delta), flush=True)
        return facts, delta

    with ThreadPoolExecutor(workers) as group:
        rows = list(group.map(one, jobs))
    output.mkdir()
    table = pd.DataFrame([a for a, _ in rows])
    details = pd.DataFrame([r for _, cases in rows for r in cases],
             columns="symbol start minute reported total buy count raw_total raw_buy raw_count last".split())
    save(table, output/"archive.csv")
    save(details, output/"differences.csv.gz")
    if frozen is not None:
        for f in output.iterdir():
            check(filehash(f) == filehash(HERE/"raw"/f.name), "published mismatch")
    print(table.groupby("venue").sum(numeric_only=True).to_string())


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    for name in ("folder", "cache", "exe", "output"):
        args.add_argument(name, type=Path)
    args.add_argument("--mirror", action="append", type=Path, default=[])
    args.add_argument("--discover", action="store_true")
    args.add_argument("--jobs", type=int, default=2, choices=(1, 2, 3))
    r = args.parse_args()
    run(r.folder, r.cache, r.exe, r.output, r.mirror, r.discover, r.jobs)
