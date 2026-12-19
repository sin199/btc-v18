"""Regenerate the frozen results from the archived observations without network access."""
import argparse
import csv
import gzip
import io
from pathlib import Path

from history import read_archive
from model import canonical, digest
from replay import historical, load_forward
from score import evaluate


def table(path, rows):
    if not rows:
        return
    stream = io.StringIO()
    fields = list(rows[0])
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    raw = stream.getvalue().encode()
    if path.suffix == ".gz":
        raw = gzip.compress(raw, mtime=0)
    path.write_bytes(raw)


def output(dest, part, tables):
    folder = dest/part
    folder.mkdir()
    for name, rows in tables.items():
        table(folder/(name+".csv"+(".gz" if name == "decisions" else "")), rows)
    print(part, tables["quality"], tables["tests"], flush=True)


def run(root, dest, selection):
    dest.mkdir(parents=True, exist_ok=False)
    archive = root/"history.jsonl.gz"
    files = []
    if selection in ("history", "all"):
        files.append(archive)
        bars, quality = read_archive(archive)
        (dest/"history.json").write_bytes(canonical(quality))
        for part in ("A", "B"):
            calls, arrived, issues = historical(bars, part)
            output(dest, part, evaluate(part, bars, calls, arrived, issues))
    if selection in ("forward", "all"):
        files.extend(sorted(f for f in root.iterdir() if f != archive and f.is_file()))
        bars, calls, arrived, issues = load_forward(root)
        output(dest, "F", evaluate("F", bars, calls, arrived, issues))
    table(dest/"inputs.csv", [dict(file=f.name, sha256=digest(f.read_bytes())) for f in files])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("dest", type=Path)
    ap.add_argument("--selection", choices=("history", "forward", "all"), default="all")
    run(**vars(ap.parse_args()))
