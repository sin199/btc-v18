"""Only request market seconds for the normalized selections outside the prior roster."""
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
import os
import sys
import pandas as pd

from near.tape import schedule
from premium.calendar import url
from premium.tape import collect, program_ok
from ..base import save, check
from ..independent import read, verify_files
from ..early.archive import pins
from ..selector.archives import COLS
from .ranking import D, ROOT


def new():
    verify_files(ROOT, "LOCK")
    verify_files(D, "LOCK")
    have = {int(r["t"]) for r in read(D/"locked/roster.csv.gz")}
    missing = [int(r["t"]) for r in read(ROOT/"locked/roster.csv")
               if r["take_N"] == "True" and int(r["t"]) not in have]
    check(missing == sorted(set(missing)) and len(missing) == 249, "missing paths")
    return missing


def jobs():
    known = pins()
    return [(d, url(d), known[d], periods) for d,periods in schedule(new()).items()]


def register(proofs, dest):
    rows = []
    for day, link, sha, blocks in jobs():
        digest, name = (proofs / (day+".CHECKSUM")).read_text().split()
        check(sha == digest and name.lstrip("*") == link.split("/")[-1], day)
        n = sum(hi-lo for _,lo,hi,_ in blocks)
        rows.append((day, link, sha, n))
    table = pd.DataFrame(rows, columns=["date","url","sha256","seconds"])
    check(table.seconds.sum() == len(new())*2220, "disjoint days")
    save(table, dest)
    print(len(table), "daily archives,", table.seconds.sum(), "seconds")


def items():
    verify_files(ROOT,"ROUTES")
    frozen = list(read(ROOT/"days.csv"))
    work = jobs()
    for row, (d,u,s,blocks) in zip(frozen, work, strict=True):
        check((row["date"],row["url"],row["sha256"]) == (d,u,s)
              and int(row["seconds"]) == sum(b-a for _,a,b,_ in blocks), d)
    return work


def decode(program, cache, dest):
    program_ok()
    cache.mkdir(parents=True, exist_ok=True)
    todo = items()
    result = []
    with ProcessPoolExecutor(int(os.environ.get("RG20E_WORKERS", "4"))) as pool:
        for i, meta in enumerate(pool.map(collect, repeat(program), repeat(cache), todo), 1):
            result.append(meta)
            if i == 1 or i%20 == 0 or i == len(todo):
                print(i, len(todo), sum(d["records"] for d in result), "raw trades", flush=True)
    tape = pd.DataFrame(result)[COLS]
    daybook = pd.read_csv(ROOT.parent/"selector/integrity/calendar/daily.csv").set_index("date")
    keys = ["sha256","bytes","records","jumps"]
    pd.testing.assert_frame_equal(daybook.loc[tape.date,keys], tape.set_index("date")[keys], check_exact=True)
    save(tape, dest)


if __name__ == "__main__":
    {"register":register, "decode":decode}[sys.argv[1]](*map(Path,sys.argv[2:]))
