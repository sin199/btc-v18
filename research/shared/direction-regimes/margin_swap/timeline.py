"""Single-pass decisions. No prices, outcomes, later timestamps or knowledge of the window end."""
import csv
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
W = ("primary", "recent")
MIN = 60_000
KEYS = ("window", "d", "arm", "month", "X", "B", "O", "fade")


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def events():
    path = HERE.parent/"margin_clock"
    for row in (HERE/"CLOCK.sha256").read_text().splitlines():
        target, name = row.split(maxsplit=1)
        require(sha256((HERE/name).read_bytes()).hexdigest() == target, name)
    with (path/"pairs.csv").open() as f:
        pairs = {(r["window"], r["d"]): int(r["keep_X"]) for r in csv.DictReader(f)
                 if r["arm"] == "P"}
    result = {w: [] for w in W}
    with (path/"locked/calls.csv").open() as f:
        for full in csv.DictReader(f):
            if full["age"] != "5":
                continue
            r = {k: full[k] for k in KEYS}
            r["XX"] = pairs.pop((r["window"], r["d"])) if r["arm"] == "P" else 0
            r["d"] = int(r["d"])
            result[r["window"]].append(r)
    require(not pairs, "leftover P")
    return result


def route(stream):
    p, sent, opened, used = 0, None, False, False
    last = {}
    for event in stream:
        d, arm = event["d"], event["arm"]
        require(arm in ("P", "J") and d % MIN == 0, "event")
        require(d >= max(last.values(), default=-1), "unsorted")
        require(d-last.get(arm, -60*MIN) >= 60*MIN, "source spacing")
        if arm == "P":
            require(d != last.get("J"), "P is first in same-time batch")
            p += 1
            if p % 2:
                opened, used, action = True, False, "first"
            else:
                action = "replaced" if used else "wait"
                opened = False
        elif d == last.get("P"):
            action = "tie"
        elif not opened:
            action = "closed"
        elif used:
            action = "full"
        else:
            action, used = "offer", True
        if action in ("offer", "wait"):
            require(sent is None or d-sent >= 60*MIN, "combined spacing")
            sent = d
        last[arm] = d
        yield dict(**event, slot=(p+1)//2, action=action)


def main(out):
    held = events()
    with out.open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[*KEYS, "XX", "slot", "action"], lineterminator="\n")
        writer.writeheader()
        for w in W:
            stream = sorted(held[w], key=lambda r: (r["d"], r["arm"] != "P"))
            writer.writerows(route(stream))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
