"""Independent touch masks from Binance monthly archives, not the scoring paths."""
import csv
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile

from index_gap.chronology_quick import prices

BASE = Path(__file__).resolve().parent
M = 60_000


def need(ok, what):
    if not ok:
        raise ValueError(what)


def cents(raw):
    z = Decimal(raw.decode())*100
    need(int(z) == z and z > 0, raw)
    return int(z)


def extract(folder, requested):
    bars = {}
    with (BASE.parent/"sources.csv").open() as f:
        pins = [r for r in csv.DictReader(f) if r["tag"] == "perp" and "2023-12" <= r["month"] <= "2026-11"]
    need(len(pins) == 36 and len({r["month"] for r in pins}) == 36, "calendar")
    seen = 0
    for r in sorted(pins, key=lambda v: v["month"]):
        path = folder/("perp-"+r["month"]+".zip")
        check, file = Path(str(path)+".CHECKSUM").read_text().split()
        need(file.lstrip("*") == r["url"].rsplit("/", 1)[-1], "official filename")
        need(check == r["sha256"] == sha256(path.read_bytes()).hexdigest(), path)
        with ZipFile(path) as z:
            member = file.lstrip("*").removesuffix(".zip")+".csv"
            need(z.namelist() == [member], member)
            count = 0
            with z.open(member) as data:
                for i, raw in enumerate(data):
                    if not i and raw.startswith(b"open_time,"):
                        continue
                    t, rest = raw.split(b",", 1)
                    clock = int(t)
                    need(clock == 1701388800000+seen*M, "gap at "+str(clock))
                    seen += 1
                    count += 1
                    if clock in requested:
                        fields = rest.split(b",", 6)
                        high, low, close = map(cents, fields[1:4])
                        need(low <= close <= high and int(fields[5]) == clock+M-1, "bounds")
                        bars[clock] = high, low, close, Decimal(fields[4].decode()) > 0
        need(count == int(r["rows"]), "month size")
    need(seen == 1_578_240 and requested == set(bars), "incomplete input")
    return bars


def run(months, output):
    with (BASE/"choices.csv").open() as f:
        clocks = sorted({int(r["d"]) for r in csv.DictReader(f)})
    requested = {t+i*M for t in clocks for i in range(-1, 35)}
    bars = extract(months, requested)
    get = prices()
    with output.open("x", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["d", "wait", "prior_mask", "up_mask", "down_mask", "empty_mask"])
        for t in clocks:
            reference = bars[t-M][2]
            for delay in (2, 5):
                start = t+delay*M
                quote = get(start)[1]
                need(quote > 0, "no entry quote")
                prior = up = down = empty = 0
                for j in range(-delay, 30):
                    h, l, _, volume = bars[start+j*M]
                    if not volume:
                        empty |= 1 << (j+delay)
                    if j < 0:
                        if 500*h >= 501*reference or 500*l <= 499*reference:
                            prior |= 1 << (j+delay)
                    else:
                        if 500*h >= 501*quote:
                            up |= 1 << j
                        if 500*l <= 499*quote:
                            down |= 1 << j
                w.writerow((t, delay, prior, up, down, empty))
    print("validated 36 monthly archives and 1578240 rows,", len(bars), "distinct required bars")


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
