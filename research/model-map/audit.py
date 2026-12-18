"""MAP-01: reprice frozen alerts and separate the event clock from direction."""
import argparse
import csv
import gzip
import hashlib
import io
import statistics as stats
import struct
import subprocess
from collections import defaultdict
from pathlib import Path

LAB = "b7764ffa2227a7f0be036d6259b8e1a459a870f4"
SHARED = "550f9ae65fc098721d1e634f821e36db4005fd30"
DAY = 288
START, END = 275 * DAY, 365 * DAY
GRID = range(START, END - 12)
T0, STEP = 1765843200000, 300000
W09 = "research/shared/w09-diagnosis/results/"
V22 = "research/shared/v22-exits/results/"


def check(condition, message):
    if not condition:
        raise ValueError(message)


class Sources:
    def __init__(self):
        self.hashes = []

    def read(self, rev, path):
        data = subprocess.check_output(["git", "show", f"{rev}:{path}"],
                                       cwd=Path(__file__).resolve().parent)
        self.hashes.append(dict(commit=rev, path=path, sha256=hashlib.sha256(data).hexdigest()))
        return gzip.decompress(data) if path.endswith(".gz") else data

    def rows(self, rev, path):
        return csv.DictReader(io.StringIO(self.read(rev, path).decode("utf-8-sig")))

    def bars(self, venue):
        name, fmt = ("binance", "<10d") if venue == "bn" else ("okx", "<9d")
        data = self.read(LAB, f"research/{name}.bin")
        bars = list(struct.iter_unpack(fmt, data))
        check(len(bars) == END and all(b[0] == T0 + i*STEP and b[1] > 0 and b[4] > 0
                                       for i, b in enumerate(bars)), "invalid bar grid")
        return bars


def events(bars):
    """Keep the first shock only, including history across the evaluation boundary."""
    last = {-1: -100, 1: -100}
    for e in range(START, END):
        base, close = bars[e-12][4], bars[e][4]
        move = close/base - 1
        if abs(move) < .01 - 1e-12:
            continue
        side = 1 if move > 0 else -1
        gap = e - last[side]
        last[side] = e
        if e < START+12 or gap <= 12:
            continue
        first = next(j for j in range(e-11, e+1) if side*(bars[j][4]/base - 1) >= .0025-1e-12)
        slots = [j for j in range(e-12, min(e-1, first)) if j in GRID
                 and side*(close/bars[j][4] - 1) >= .0075-1e-12
                 and side*(close/bars[j+2][1] - 1) >= .005-1e-12]
        yield e, side, first, slots


def maximum(graph):
    """Maximum cardinality over fixed timestamps, with sides unconstrained."""
    owners = {}

    def assign(e, seen):
        for i in graph[e]:
            if i in seen:
                continue
            seen.add(i)
            if i not in owners or assign(owners[i], seen):
                owners[i] = e
                return True
        return False

    return sum(assign(e, set()) for e in graph)


def pair(pool, signals):
    hits, early, graph, ahead = {}, set(), {}, {}
    for e, side, first, slots in pool:
        graph[e] = [i for i in slots if i in signals]
        ahead[e] = [i for i in graph[e] if (first-i)*300 - 15 >= 600]
        for i in graph[e]:
            if signals[i] == side and i not in hits:
                hits[i] = e
                if i in ahead[e]:
                    early.add(i)
                break
    return hits, early, maximum(graph), maximum(ahead)


def outcome(bars, i, side):
    close, x, y = bars[i][4], bars[i+2][1], bars[i+12][4]
    a, b = x*(1+side*.0002), y*(1-side*.0002)
    net = (side*(b-a) - .0005*(a+b)) * 10000/x
    return side*(y-close) > 0, side*(y/x-1)*10000, net


def economics(bars, signals):
    correct, gross, net = zip(*(outcome(bars, i, side) for i, side in signals.items()))
    return dict(n=len(gross), correct_close=sum(correct), correct_delayed=sum(g > 0 for g in gross),
                right_but_nonpositive=sum(g > 0 and n <= 0 for g, n in zip(gross, net)),
                net_wins=sum(n > 0 for n in net), gross_bp=stats.mean(gross), net_bp=stats.mean(net))


def original(row, clean):
    if clean:
        return int(row["side"]), int(row["e"]) if row["e"] else None
    event = int(float(row["hitT"])) if row["hitT"] else None
    return int(row["s"]), (event-T0)//STEP - 1 if event else None


def audit_calls(venue, name, rows, bars, pool, tables):
    clean = name == "Clean"
    signals = {}
    expected = {}
    for row in rows:
        i = int(row["i"])
        side, target = original(row, clean)
        check(i in GRID and i not in signals and abs(side) == 1, (name, i))
        signals[i] = side
        if target is not None:
            expected[i] = target
        _, gross, net = outcome(bars, i, side)
        finish = "finish" if clean else "end"
        check(abs(float(row["entry"])-bars[i+2][1]) < 1e-7 and
              abs(float(row[finish])-bars[i+12][4]) < 1e-7 and
              abs(float(row["gross"])-gross) < 1e-6, ("price", name, i))
        ref = net if clean else gross-10*(1+bars[i+12][4]/bars[i+2][1])
        check(abs(float(row["net_bp" if clean else "net"])-ref) < 1e-6, ("original cost", i))
    hits, early, ceiling, earlier = pair(pool, signals)
    check(hits == expected and len(hits) == sum(r["hit"] == "True" for r in rows), name)
    if clean:
        check(early == {int(r["i"]) for r in rows if r["early"] == "True"}, "W09 early")
    key = dict(venue=venue, model=name)
    for side in (0, 1, -1):
        sub = {i: s for i, s in signals.items() if not side or s == side}
        tables["signals"].append(dict(**key, side=side, **economics(bars, sub),
            events=sum(not side or s == side for _, s, _, _ in pool),
            hits=len(sub.keys() & hits.keys()), early=len(sub.keys() & early)))
    tables["timing"].append(dict(**key, events=len(pool), hits=len(hits), ceiling=ceiling,
                                 outside=len(pool)-ceiling, early=len(early), early_ceiling=earlier))
    for k in range(3):
        group = {i: s for i, s in signals.items() if (i-START)//(30*DAY) == k}
        tables["periods"].append(dict(**key, period=k+1, **economics(bars, group),
                                      hits_by_alert_day=len(group.keys() & hits.keys())))
    return signals


def compare_d1(sources, venue, bars, signals, tables):
    d1 = {}
    for r in sources.rows(SHARED, V22 + f"{venue}-D1.csv.gz"):
        i, s = int(r["i"]), int(r["side"])
        if i not in GRID:
            continue
        check(i not in d1 and abs(s) == 1 and abs(float(r["entry"])-bars[i+2][1]) < 1e-7
              and abs(float(r["h55"])-outcome(bars, i, s)[2]) < 1e-6, ("D1", venue, i))
        d1[i] = s
    check(sorted(d1) == list(GRID), "incomplete D1")
    for label, include in (("alert", True), ("other", False)):
        sub = {i: s for i, s in d1.items() if (i in signals) == include}
        moves = [abs(outcome(bars, i, s)[1]) for i, s in sub.items()]
        tables["direction"].append(dict(venue=venue, times=label, **economics(bars, sub),
            abs_mean_bp=stats.mean(moves), abs_median_bp=stats.median(moves),
            abs_ge50=sum(m >= 50-1e-8 for m in moves),
            disagree_with_alert=sum(d1[i] != signals[i] for i in sub) if include else ""))


def calculate():
    sources = Sources()
    tables, calls = defaultdict(list), defaultdict(list)
    for r in sources.rows(LAB, "research/ref/alerts.csv"):
        if r["method"] in ("Price", "Neutral", "R15"):
            calls[r["k"], r["method"]].append(r)
    for r in sources.rows(SHARED, W09+"calls.csv.gz"):
        if r["period"] == "main" and r["policy"] == "Clean":
            calls[r["venue"], "Clean"].append(r)
    limits = {r["venue"]: r for r in sources.rows(SHARED, W09+"limits.csv")
              if r["period"] == "main" and r["policy"] == "Clean"}
    for venue in ("bn", "okx"):
        bars = sources.bars(venue)
        pool = list(events(bars))
        for name in ("Price", "R15", "Neutral", "Clean"):
            signals = audit_calls(venue, name, calls[venue, name], bars, pool, tables)
            if name == "Clean":
                match = tables["timing"][-1]
                for key, col in (("events", "events"), ("ceiling", "either_side_bound"),
                                 ("early_ceiling", "early_bound")):
                    check(match[key] == int(limits[venue][col]), (venue, col))
                compare_d1(sources, venue, bars, signals, tables)
    tables["sources"] = sources.hashes
    return tables


def write(dest, tables):
    dest.mkdir(parents=True, exist_ok=False)
    for name, rows in tables.items():
        with (dest/f"{name}.csv").open("x", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            for row in rows:
                writer.writerow({k: f"{v:.8f}" if isinstance(v, float) else v for k, v in row.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    write(parser.parse_args().dest, calculate())
