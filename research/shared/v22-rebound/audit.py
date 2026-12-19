"""Independent replay from public prices and the locked signal clock. No scorer imports."""
from collections import defaultdict
import csv
from datetime import datetime, timezone
import gzip
from hashlib import sha256
import json
from math import isclose, log, sqrt
from pathlib import Path
import sys

import numpy as np

M = 60000
DAY = M*1440
ZERO = int(datetime(2022, 7, 1, tzinfo=timezone.utc).timestamp()*1000)


def rows(file):
    op = gzip.open if file.suffix == ".gz" else open
    with op(file, "rt") as f:
        yield from csv.DictReader(f)


def eq(a, b):
    if a is None or b is None:
        assert a == b, (a, b)
    else:
        assert isclose(a, b, rel_tol=1e-11, abs_tol=1e-10), (a, b)


def prices(file):
    minutes, swaps = {}, {}
    with gzip.open(file) as src:
        for line in src:
            obj = json.loads(line)
            if "body" not in obj or obj["exit"]:
                continue
            assert sha256(obj["body"].encode()).hexdigest() == obj["sha256"]
            if "history-candles?" not in obj["url"]:
                continue
            dest = minutes if "bar=1m" in obj["url"] else swaps
            for r in json.loads(obj["body"])["data"]:
                t = int(r[0])
                assert t not in dest
                assert r[8] == "1"
                vals = tuple(round(float(x)*10) for x in r[1:5])
                assert all(float(x) == z/10 for x, z in zip(r[1:5], vals))
                o, h, l, c = vals
                assert h >= max(o,c) and min(o,c) >= l > 0
                dest[t] = (*vals, min(map(float,r[5:8])) > 0)
    bad = set()
    for t, candle in swaps.items():
        block = [minutes.get(t+j*M) for j in range(5)]
        if not all(block) or (block[0][0], max(x[1] for x in block),
                             min(x[2] for x in block), block[-1][3]) != candle[:4]:
            bad.add(t)
    for t in bad:
        del swaps[t]
        for j in range(5):
            minutes.pop(t+j*M, None)
    return ({t: v for t, v in minutes.items() if v[-1]},
            {t+5*M: v[3] for t, v in swaps.items() if v[-1]})


def read_number(s):
    return float(s) if s else None


def flag(x):
    return int(x > 0)-int(x < 0)


def verify(archive, frozen, results):
    minute, closes = prices(archive)
    data = {}
    controls = defaultdict(list)
    count = defaultdict(int)
    for row in rows(frozen/"clock.csv.gz"):
        t = int(row["T"])
        side = int(row["v15"]) if row["v15"] else None
        assert side in (1, -1, 0, None)
        c = [closes.get(t-k*M) for k in range(0, 65, 5)]
        reg = vol = None
        if all(c):
            length = sum(abs(x-y) for x,y in zip(c, c[1:]))
            reg = int(not length or abs(c[0]-c[12])*10 < length*3)
            vol = sqrt(sum(log(x/y)**2 for x,y in zip(c, c[1:])))*10000
        eq(reg, read_number(row["range"]))
        eq(vol, read_number(row["vol_bp"]))
        starts = [minute.get(t+x*M) for x in (1, 32)]
        ends = [minute.get(t+(x-1)*M) for x in (31, 46, 61, 62)]
        p, u = [z[0] if z else None for z in starts]
        q, q45, q60, v = [z[3] if z else None for z in ends]
        change = q-p if p and q else None
        size = abs(change)/p*10000 if change is not None else None
        data[t] = (reg, side, vol, size, change, (p,q,q45,q60,u,v))
        if t < ZERO or not side:
            continue
        count["calls"] += 1
    assert list(data) == list(range(ZERO-28*DAY, ZERO+180*DAY, 5*M))
    for t, (reg, side, vol, size, change, prices_) in data.items():
        u,v = prices_[-2:]
        if side == 0 and reg and change is not None and u and v:
            for s in [-1, 1]:
                if s*change <= 0:
                    controls[s,(t//(360*M))%4].append((t, size, vol, int(s*(v-u) > 0)))
    pairbook = defaultdict(list)
    for rec in rows(results/"pairs.csv.gz"):
        pairbook[int(rec["T"])].append(tuple(int(rec[x]) for x in
                                          ("rank","control_T","direction","right")))
    samples = defaultdict(list)
    for j, row in enumerate(rows(results/"ledger.csv.gz")):
        t = int(row["T"])
        assert t == ZERO+j*5*M
        reg, side, vol, size, change, values = data[t]
        p,q,q45,q60,u,v = values
        eq(reg, read_number(row["range"]))
        eq(side, read_number(row["v15"]))
        for k, x in zip("p1 c31 c46 c61 p32 c62".split(), values):
            eq(x/10 if x else None, read_number(row[k]))
        valid = reg is not None and change is not None
        due = bool(u and v)
        a = -flag(change) if valid else None
        eq(a, read_number(row["A_direction"]))
        hit = bool(valid and side and change*side > 0)
        target = bool(valid and side and reg and not hit)
        assert int(row["B_target"]) == int(target)
        count["targets"] += int(target)
        count["calls_known"] += int(side is not None)
        count["calls_priced"] += int(bool(valid and due and side))
        count["priced"] += int(valid and due)
        count["flat"] += int(valid and due and not change)
        benchmark = None
        if target:
            options = [(abs(x-size)+abs(y-vol),-past,z) for past,x,y,z in controls[side,t//(360*M)%4]
                       if 65*M <= t-past <= 28*DAY]
            matches = []
            for _, neg, correct in sorted(options):
                if all(abs(-neg-prev[1]) >= 65*M for prev in matches):
                    matches.append((len(matches)+1, -neg, side, correct))
                    if len(matches) == 20:
                        break
            assert matches == pairbook.pop(t, [])
            count["pairs"] += len(matches)
            if len(matches) == 20:
                benchmark = sum(x[3] for x in matches)/20
                count["matched"] += int(due)
        eq(benchmark, read_number(row["control_accuracy"]))
        if not (valid and due):
            continue
        def add(group, d, ref=0.):
            signed = (v-u)*d
            samples[group].append((t, d, int(signed>0), ref, 10000*signed/u,
                                   (10000*signed-7*(u+v))/u, (10000*signed-15*(u+v))/u,
                                   int(200*abs(signed) >= u), int(200*signed >= u),
                                   int((t+32*M)//(480*M) < (t+62*M)//(480*M))))
        if a:
            add("A_range" if reg else "A_other", a)
        if side:
            add("B_first_right" if hit else "B_range" if reg else "B_other", side)
        if benchmark is not None:
            add("B_matched", side, benchmark)
    assert not pairbook and j+1 == 51840
    counts = json.loads((results/"verdict.json").read_text())
    for name in "priced calls calls_known calls_priced targets pairs matched flat".split():
        assert counts[name] == count[name], (name, count[name])
    for row in rows(results/"summary.csv"):
        seq = samples[row["group"]]
        keep = []
        for x in seq:
            part = row["split"]
            if ((part == "first90" and x[0] >= ZERO+90*DAY)
                    or (part == "last90" and x[0] < ZERO+90*DAY)
                    or (part == "long" and x[1] < 0) or (part == "short" and x[1] > 0)
                    or (part == "spaced65" and keep and x[0]-keep[-1][0] < 65*M)):
                continue
            keep.append(x)
        assert len(keep) == int(row["n"])
        if keep:
            x = np.asarray(keep)
            for col, k in enumerate("accuracy control_accuracy gross_bp net_bp stress_bp abs50 same50".split(), 2):
                if col != 3 or row["group"] == "B_matched":
                    eq(x[:, col].mean(), float(row[k]))
            eq(abs(x[:, 4]).mean(), float(row["abs_bp"]))
            assert x[:, 2].sum() == int(row["right"])
            assert x[:, 9].sum() == int(row["settlement_crossings"])
    # Different resampling implementation: draw a day matrix, index raw daily sums.
    r = np.random.default_rng(2206)
    starts = r.integers(180, size=(10000, 26))
    ix = np.column_stack([(starts[:, j//7]+j%7)%180 for j in range(180)])
    def rep(key):
        nums, den = np.zeros(180), np.zeros(180)
        for time, _, hit, base, *_ in samples[key]:
            d = (time-ZERO)//DAY
            nums[d] += hit-base
            den[d] += 1
        with np.errstate(invalid="ignore"):
            return nums.sum()/den.sum(), nums[ix].sum(1)/den[ix].sum(1)
    a, aa = rep("A_range")
    b, bb = rep("A_other")
    tests = list(rows(results/"tests.csv"))
    for row, (point, sample) in zip(tests, [(a-b,aa-bb),(a-.5,aa-.5),rep("B_matched")], strict=True):
        good = sample[np.isfinite(sample)]
        assert len(good) == int(row["valid"])
        if len(good):
            eq(float(row["point"]), point)
            lo, hi = np.percentile(good, [100/120, 11900/120])
            eq(float(row["low"]), lo)
            eq(float(row["high"]), hi)
    print(f"Checked {len(data)} clocks, {j+1} outcomes, {count['pairs']} controls and 3 intervals.")


if __name__ == "__main__":
    assert __debug__
    verify(*map(Path, sys.argv[1:]))
