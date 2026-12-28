"""Receipt stability of the price-only schedule and the model at the SAME 181 delays.

Reuses model marks on overlap; the two timing lists never borrow each other's direction.
"""
import gzip
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from ..base import HERE, M, START, check, inputs, dump, save, previous
from ..delivery import (C, COST, OFF, WATCH, measure, observe, read_marks,
                        roster, windows)
from ..independent import verify_files
from .archives import ids, items
from .choose import HOME


def extract(cache, minutes, prices, out):
    """Only new anchors. Four pinned delays must match the normal pricing run."""
    times = np.array(ids(), dtype=np.int64)
    p, _ = inputs(minutes)
    before = p[(times - START) // M - 1, 3]
    tape = windows(cache, times, items())
    marks = np.empty((len(times), len(OFF), len(C)), dtype=np.int64)
    for begin in range(0, len(times), 24):
        block = slice(begin, begin+24)
        marks[block] = observe(tape[block], before[block])
    truth = pd.read_csv(prices/"quotes.csv.gz").set_index(["t", "lag"])
    for delay in [180, 210, 270, 360]:
        ref = truth.xs(delay, level="lag").loc[times, C]
        check(np.array_equal(marks[:, delay-180], ref.to_numpy()), ("fixed receipt", delay))
    meta = dict(columns=C, schedule_sha256=sha256(times.tobytes()).hexdigest(),
                sha256=sha256(marks.tobytes()).hexdigest(), shape=list(marks.shape),
                missing=int(((marks[:, :, 0] == 0) | (marks[:, :, 2] == 0)).sum()))
    out.mkdir(parents=True, exist_ok=False)
    with gzip.GzipFile(filename=str(out/"marks.npy.gz"), mode="xb",
                       compresslevel=6, mtime=0) as f:
        np.save(f, marks, allow_pickle=False)
    dump(meta, out/"info.json")
    print(meta)


def pool(folder):
    verify_files(HOME, "CHOICES")
    verify_files(HERE, "JITTER")
    previous("settlements.csv")
    f = pd.read_csv(HOME/"locked/roster.csv")
    old = roster()
    a = f[f.take_M]
    b = f[~f.take_M]
    check(f.t.is_monotonic_increasing and f.t.is_unique and
          a.t.tolist() == old.t.tolist() and a.M.tolist() == old.direction.tolist() and
          b.t.tolist() == ids() and b.take_F.all() and f.take_F.sum() == 1650, "roster")
    data = np.empty((len(f), len(OFF), len(C)), dtype=np.int64)
    data[a.index] = read_marks(HERE/"marks", old)
    data[b.index] = read_marks(folder, b)
    return f, data


def stability(values):
    out = {}
    for k in WATCH:
        v = values[k]
        check(v.dtype == bool and v.shape[1] == len(OFF), "receipt grid")
        count = v.sum(axis=1)
        ends = v[:, 0] & v[:, -1]
        out[k+"_n"] = count
        out[k+"_ends"] = ends
        out[k+"_all"] = count == len(OFF)
        out[k+"_none"] = count == 0
        out[k+"_unstable"] = ends & (count < len(OFF))
        check(np.array_equal(ends, out[k+"_all"] | out[k+"_unstable"]), k)
    return out


def compare(curve):
    fixed = ["window", "clock", "group", "lag"]
    a = curve[curve.method == "MM"].set_index(fixed)
    b = curve[curve.method == "FF"].set_index(fixed)
    check(a.index.is_unique and a.index.equals(b.index), "same delay")
    diff = pd.DataFrame(dict(n_M=a.n, n_F=b.n), index=a.index)
    for k in WATCH:
        diff[k+"_diff"] = a[k]/a.n - b[k]/b.n
    for k in COST:
        diff[k+"_diff"] = a[k]-b[k]
    return diff.reset_index()


def check_replay(curve, stability_table, results):
    model = curve[curve.method == "MM"].drop(columns="method").rename(columns={"clock":"method"})
    for path, actual in [("curve.csv.gz", model), ("stable.csv", stability_table[
            stability_table.method == "MM"].drop(columns="method").rename(columns={"clock":"method"}))]:
        truth = pd.read_csv(HERE/"delivery"/path).query("method != 'X'")
        key = ["window", "method", "group"] + (["lag"] if "lag" in truth else [])
        pd.testing.assert_frame_equal(actual[truth.columns].sort_values(key, ignore_index=True),
            truth.sort_values(key, ignore_index=True), rtol=1e-12, atol=1e-10)
    fixed = curve[curve.lag.isin([180, 210, 270, 360])].rename(columns={
        "first":"first_correct", "first_wrong":"first_opposite", "first_fast":"fast"})
    check_grid = pd.read_csv(results/"summary.csv")
    original = check_grid[(check_grid["mode"] == "first") & check_grid.method.isin(["MM", "FF"])
                          & (check_grid.lag <= 360)]
    columns = [c for c in fixed if c in original and c != "no_touch"]
    # Main ledger includes unavailable starts in no_touch; here they are a distinct group.
    fixed = fixed.assign(no_touch=fixed.no_touch+fixed.no_entry)
    columns += ["no_touch"]
    keys = ["window", "clock", "method", "group", "lag"]
    pd.testing.assert_frame_equal(fixed[columns].sort_values(keys, ignore_index=True),
        original[columns].sort_values(keys, ignore_index=True), check_dtype=False, rtol=1e-12, atol=1e-10)
    return len(fixed)


def run(folder, results, out):
    f, data = pool(folder)
    series, individual, stats = [], [], []
    for code in "MF":
        book = f[f["take_"+code]]
        for (w, c), g in book.groupby(["window", "clock"]):
            d = g[code].to_numpy()
            check((np.abs(d) == 1).all(), "released direction")
            scored = measure(data[g.index], d)
            counts = stability(scored)
            individual.append(pd.DataFrame(dict(t=g.t.to_numpy(), window=w, clock=c,
                               method=2*code, d=d, **counts)))
            for group, mask in [("all", d != 0), ("long", d == 1), ("short", d == -1)]:
                keys = dict(window=w, clock=c, method=2*code, group=group, n=int(mask.sum()))
                sums = {k:(np.nanmean(a[mask], axis=0) if k in COST else a[mask].sum(0))
                        for k, a in scored.items()}
                series.append(pd.DataFrame(dict(**keys, lag=OFF, wait=OFF-60, **sums)))
                stats.append(dict(**keys, **{k:a[mask].sum() for k, a in counts.items()
                                              if not k.endswith("_n")}))
    curve = pd.concat(series, ignore_index=True)
    stable = pd.DataFrame(stats)
    track = pd.concat(individual, ignore_index=True)
    checked = check_replay(curve, stable, results)
    diff = compare(curve)
    out.mkdir(parents=True, exist_ok=False)
    for name, table in [("curve.csv.gz", curve), ("stable.csv", stable),
                        ("individual.csv.gz", track), ("gaps.csv.gz", diff)]:
        save(table, out/name)
    print("verified", checked, "fixed-lag groups")
    print(stable.query("group == 'all'")[["window","clock","method","n","right_ends",
            "right_all","right_unstable","early_all","positive_all"]].to_string(index=False))


if __name__ == "__main__":
    {"extract":extract, "score":run}[sys.argv[1]](*map(Path, sys.argv[2:]))
