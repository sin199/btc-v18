"""A small Python-only check of the two anchors. No external packages or network required."""
from array import array
from ast import literal_eval
from bisect import bisect_left
from collections import Counter, defaultdict
from itertools import accumulate
import sys
from zipfile import ZipFile
from .schedule import HERE, read, check, verify


def numeric(z, name):
    with z.open(name+".npy") as f:
        check(f.read(8) == b"\x93NUMPY\x01\x00", "expected a version-1 numeric buffer")
        header = literal_eval(f.read(int.from_bytes(f.read(2), "little")).decode("latin1").strip())
        check(not header["fortran_order"] and header["descr"] in ("<i4", "<i8"), name)
        values = array("i" if header["descr"] == "<i4" else "q")
        values.frombytes(f.read())
        if sys.byteorder != "little":
            values.byteswap()
        count = 1
        for size in header["shape"]:
            count *= size
        check(count == len(values), "buffer dimension")
        return values


def load(z, key, columns):
    data = [array("q", accumulate(numeric(z, key+"_"+tag))) for tag in columns]
    bounds = numeric(z, key+"_bounds")
    check(bounds[0] == 0 and all(len(v) == bounds[-1] for v in data), "offsets")
    return [(a, b, *data) for a, b in zip(bounds, bounds[1:])]


def quote(chunk, lag):
    lo, hi, time, px = chunk
    j = bisect_left(time, lag, lo, hi)
    return px[j] if j < hi and time[j] < lag+10000 else 0


def run():
    verify("PINS", "LOCK", "SOURCE", "METHOD", "BEFORE", "MARKET", "RULES", "EXTENSION", "OUTPUT")
    lock = list(read(HERE/"lock/calls.csv"))
    with ZipFile(HERE/"market/before.npz") as z:
        anchor, times = numeric(z, "anchor"), numeric(z, "d")
        before = load(z, "pre", ["ms", "high", "low"])
    with ZipFile(HERE/"market/after.npz") as z:
        check(times == numeric(z, "d"), "quote dates")
        start, stop = (load(z, k, ["ms", "price"]) for k in ("entry", "end"))
    groups = defaultdict(Counter)
    kept = {}
    for i, (k, pre, x, y) in enumerate(zip(lock, before, start, stop, strict=True)):
        check(int(k["d"]) == times[i], "decision time")
        direction = int(k["X"])
        ref = anchor[2*i+1]
        for wait in (2, 5):
            lag = wait*60000
            lo, hi, stamps, up, down = pre
            pos = bisect_left(stamps, lag-15000, lo, hi)
            keep = False
            if ref > 0 and pos > lo:
                move = up[pos-1]-ref if direction == 1 else ref-down[pos-1]
                keep = 1000*move < ref
            kept[int(k["d"]), wait] = keep
            a, b = quote(x, lag), quote(y, lag)
            ok = a > 0 and b > 0 and (b-a)*direction > 0
            for cal in ("Wait", "Swap"):
                if k[cal] == "1":
                    for side in ("all", "long" if direction > 0 else "short"):
                        for rule in ("X", "Guard"):
                            r = groups[k["window"], cal, wait, rule, side]
                            send = rule == "X" or keep
                            r.update(dict(n=1, issued=int(send), right=int(send and ok), cancelled=int(not send),
                                          cancelled_right=int(not send and ok)))
    for k in read(HERE/"expiry.csv"):
        for wait, field in ((2, "fast"), (5, "slow")):
            check(int(k[field]) == kept.pop((int(k["d"]), wait)), "retention")
    for r in read(HERE/"results/summary.csv"):
        if r["rule"] not in ("X", "Guard"):
            continue
        index = r["window"], r["calendar"], int(r["minutes"]), r["rule"], r["side"]
        row = groups.pop(index)
        check(all(int(r[k]) == value for k, value in row.items()), index)
        if r["side"] == "all":
            print(" ".join(map(str, index[:4])), f"{row['right']}/{row['issued']}",
                  f"cancelled={row['cancelled']} lost={row['cancelled_right']}")
    check(not groups and not kept, "missing summaries")
    print("PASS public buffers, observations before the cutoff and endpoint directions")


if __name__ == "__main__":
    run()
