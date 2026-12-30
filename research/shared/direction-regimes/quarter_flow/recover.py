"""Resume the strict quarterly reader. Only byte-identical adjacent raw lines may be folded."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import argparse
import json

import numpy as np

from margin_clock.common import filehash, check
from .flow import verify
from .quarter_ticks import (HERE, aggregate, archive, bounds, key, paths, read_cache,
                            read_pins, run, schedule)


def fold(source, dest):
    discarded = 0
    witness = sha256()
    with ZipFile(source) as z, ZipFile(dest, "x") as clean:
        check(z.namelist() == [source.stem+".csv"], "archive member")
        with z.open(z.namelist()[0]) as f, clean.open(dest.stem+".csv", "w") as g:
            previous = None
            for i, line in enumerate(f):
                if line == previous and line.split(b",", 1)[0].isdigit():
                    discarded += 1
                    witness.update(str(i).encode()+b" "+line)
                else:
                    g.write(line)
                previous = line
    check(discarded > 0, ("no adjacent exact repetition", source.name))
    return discarded, witness.hexdigest()


def prepare(cached, samples, binary, workers):
    verify("INPUT", "TICKS", "RECOVERY")
    pins = read_pins(HERE/"inputs/quarters.csv")
    jobs = [j for j in schedule() if pins[j.url]["status"] == "OK"]
    cached.mkdir(exist_ok=True)
    exe = binary.resolve(strict=True)

    def work(job):
        target = paths(cached, job)
        if target.exists():
            _, m = read_cache(cached, job)
            if m.get("folded", 0):
                check(m["fold_rule"] == filehash(HERE/"RECOVERY.sha256"), "version")
            return
        with TemporaryDirectory(dir=cached) as temp:
            folder = Path(temp)
            f = archive(folder, samples, job)
            expected, name = Path(str(f)+".CHECKSUM").read_text().split()
            check(name.lstrip("*") == f.name and expected == filehash(f), "archive digest")
            a, b = bounds(job)
            args = (exe, a, (b-a)//60000, 1 if job.market == "cm" else 1000)
            details = {}
            try:
                table, gaps = aggregate(f, *args)
            except ValueError as problem:
                if str(problem) != "order":
                    raise
                path = folder/"ordered.zip"
                n, witness = fold(f, path)
                # The original strict time/order check and both decoders run unchanged.
                table, gaps = aggregate(path, *args)
                details.update(folded=n, line_digest=witness, fold_rule=filehash(HERE/"RECOVERY.sha256"))
            meta = dict(key=key(job), sha256=expected, bytes=f.stat().st_size, gaps=gaps,
                        reader=filehash(HERE/"TICKS.sha256"), minute_sha256=sha256(table.tobytes()).hexdigest(),
                        **details)
            np.savez_compressed(folder/"rebuilt.npz", table=table, note=json.dumps(meta, sort_keys=True))
            (folder/"rebuilt.npz").replace(target)
            print(job.name, "unique", int(table[:, 2].sum()), "folded", details.get("folded", 0), flush=True)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(work, jobs))


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    for name in ("folder", "cache", "exe", "output"):
        args.add_argument(name, type=Path)
    args.add_argument("--mirror", action="append", type=Path, default=[])
    args.add_argument("--discover", action="store_true")
    args.add_argument("--jobs", type=int, default=2, choices=(1, 2, 3))
    r = args.parse_args()
    prepare(r.cache, r.mirror, r.exe, r.jobs)
    run(r.folder, r.cache, r.exe, r.output, r.mirror, r.discover, r.jobs)
