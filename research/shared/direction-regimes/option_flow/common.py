"""Pinned inputs and deterministic output helpers."""
from hashlib import sha256
from pathlib import Path
import csv
import gzip
import io
import json

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
Q = ROOT / "quarter_flow"
M = 60_000
DAY = M * 1_440
FIRST = 1733011200000   # 2024-12
A = 1748736000000       # 2025-06
B = 1764547200000       # 2025-12
C = 1780272000000       # 2026-06
D = 1796083200000       # 2026-12
BLOCKS = (A, B, C, D)
SPLITS = {"primary": (A, C), "recent": (C, D)}


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        obj = sha256()
        while part := f.read(1024*1024):
            obj.update(part)
        return obj.hexdigest()


def verify(*manifests):
    for name in manifests:
        for line in (HERE / (name+".sha256")).read_text().splitlines():
            expected, file = line.split("  ", 1)
            p = (HERE/file).resolve()
            ensure(p.is_relative_to(ROOT) and digest(p) == expected, ("pin", file))


def slots():
    with (Q/"lock/calls.csv").open() as file:
        rows = [(int(r["h"]), int(r["d"])) for r in csv.DictReader(file) if FIRST <= int(r["d"]) < D]
    distinct = sorted(set(h for h, _ in rows))
    ensure(len(rows) == 1295 and len(distinct) == 1246, "prior size")
    ensure(all(d == h+M and h % (5*M) == 0 for h, d in rows), "grid")
    return distinct


def write_rows(path, rows):
    rows = iter(rows)
    head = next(rows)
    with path.open("xb") as f:
        sink = gzip.GzipFile(filename="", fileobj=f, mode="wb", compresslevel=6,
                             mtime=0) if path.suffix == ".gz" else f
        with io.TextIOWrapper(sink, encoding="utf-8", newline="") as out:
            w = csv.DictWriter(out, fieldnames=list(head), lineterminator="\n")
            w.writeheader()
            w.writerow(head)
            w.writerows(rows)


def write_json(path, data):
    with path.open("x") as f:
        json.dump(data, f, indent=2, sort_keys=True, allow_nan=False, ensure_ascii=False)
        f.write("\n")
