"""Independent calendar, first touch and score replication. No calls to training/forecast code."""
from hashlib import sha256
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd
from scipy.optimize import root
from scipy.special import expit

from .audit_source import HERE, S, M, E, require, write

A, B = 1701388800000, 1780272000000
D = 1440*M


def replay(data, calls, screen, clock):
    t = S+(data[:, 0]+1)*M
    ids = np.flatnonzero(data[:, -1])
    val = data[ids, 4 if clock == "Q" else 1]
    frame = pd.Series(abs(val), index=pd.to_datetime(t[ids], unit="ms", utc=True))
    roll = frame.rolling("120D", closed="both")
    # The current row is in this window. Remove exactly one from its last tied rank.
    n = roll.count().to_numpy(dtype=np.int64)-1
    ge = roll.rank(ascending=False, method="max").to_numpy(dtype=np.int64)-1
    indexes = np.flatnonzero(t >= A)
    hist = np.full(len(t), -1)
    hist[ids] = ge
    require(np.array_equal(t[indexes], screen.d) and np.array_equal(hist[indexes], screen["ge_"+clock]),
            "rolling rank")
    labels = np.full(len(t), "missing", dtype="<U7")
    labels[data[:, 6] == 0] = "wide"
    labels[data[:, 5] == 0] = "bar"
    last = 0
    sends = []
    for i, y in enumerate(ids):
        if t[y] < A:
            continue
        if t[y] > (B if t[y] < B else E)-41*M:
            label = "end"
        elif n[i] < 4096:
            label = "warm"
        elif val[i] == 0:
            label = "zero"
        elif ge[i] > 149:
            label = "rank"
        elif t[y] < last+60*M:
            label = "cool"
        else:
            last = t[y]
            label = "send"
            sends.append([last, last-M, *data[y, 1:5], n[i], ge[i]])
        labels[y] = label
    require(np.array_equal(labels[indexes], screen[clock]), ("screen", clock))
    a = calls.loc[calls.clock == clock]
    require(np.array_equal(sends, a[["d", "h", "p", "u", "c", "q", "n", "ge"]]), ("roster", clock))
    require(np.array_equal(a.month, pd.to_datetime(a.d, unit="ms", utc=True).dt.strftime("%Y-%m")) and
            np.array_equal(a.window, np.where(a.d < B, "primary", "recent")), "periods")
    return len(sends)


def vector(p, data):
    end = data[:, 0]-1
    price = p[end, 3]
    vals = [10000*(price-p[end-i, 3])/p[end-i, 3] for i in (1, 5, 15, 60)]
    for length in (5, 15):
        a = p[end[:, None]-np.arange(length), 4:6].sum(axis=1)
        vals.append(2*a[:, 1]/a[:, 0]-1)
    for length in (11, 60):
        sub = end[:, None]-np.arange(length)
        high, low = np.max(p[sub, 1], axis=1), np.min(p[sub, 2], axis=1)
        vals.append(np.where(high == low, .5, (price-low)/np.maximum(high-low, 1)))
    vals.append((high-low)*10000/low)
    other = data[:, 1:5]*1e-4
    perp, u, coin, q = other.T
    return np.column_stack((*vals, perp, u, coin, q, q-perp, abs(q)*vals[2]))


def labels(p, d):
    outcomes = []
    for delta in (2, 5):
        r = d+delta
        baseline = p[r, 0]
        above = np.full(len(d), 99)
        below = np.full(len(d), 99)
        for off in range(29, -1, -1):
            above[(p[r+off, 1]-baseline)*500 >= baseline] = off
            below[(baseline-p[r+off, 2])*500 >= baseline] = off
        outcomes.append((np.sign(below-above), np.sign(p[r+30, 0]-baseline)))
    agree = np.array(outcomes).sum(axis=0)
    return np.column_stack([side == j for side in agree for j in [2, -2]]).astype(int)


def refit(x, y, test, frozen):
    mu = x.mean(axis=0)
    sd = np.sqrt(np.mean((x-mu)**2, axis=0))
    sd[sd == 0] = 1.
    require(np.allclose(frozen["scale"], sd, rtol=1e-11, atol=1e-12) and
            np.allclose(frozen["mean"], mu, rtol=1e-11, atol=1e-12), "moments")

    def prep(a):
        return np.column_stack([np.ones(len(a)), np.maximum(-4, np.minimum(4, (a-mu)/sd))])

    a = prep(x)
    reg = np.eye(a.shape[1])*50
    reg[0, 0] = 0.
    coef = []
    errors = []
    for n, outcome in zip(("up", "down"), y.T, strict=True):
        def residual(b):
            return a.T @ (expit(a @ b)-outcome) + reg @ b

        def jac(b):
            means = expit(a @ b)
            return a.T @ (a*(means*(1-means))[:, None])+reg

        cand = root(residual, np.zeros(a.shape[1]), jac=jac, method="lm",
                    options=dict(xtol=1e-12, ftol=1e-12, gtol=1e-12)).x
        err = float(np.max(abs(cand-np.array(frozen[n]))))
        require(np.abs(residual(cand)).max() < 1e-7 and err < 1e-8, ("parameters", n, err))
        coef.append(cand)
        errors.append(err)
    b = np.column_stack(coef)
    pred = expit(prep(test) @ b)
    return np.rint((pred[:, 0]-pred[:, 1])*1e8).astype(int), (mu, sd, b), max(errors)


def audit_blocks(p, data, calls):
    cuts = [int(pd.Timestamp(f"{year}-{m:02d}-01", tz="UTC").timestamp())*1000
            for year in range(2023, 2027) for m in (6, 12) if (year, m) >= (2023, 12)]
    record = json.loads((HERE/"lock/models.json").read_text())["blocks"]
    extra = json.loads((HERE/"transfer/base.json").read_text())
    rows = []
    previous = None
    for a, b, model, fourth in zip(cuts[:-1], cuts[1:], record, extra, strict=True):
        t = S+(data[:, 0]+1)*M
        indexes = np.flatnonzero((t >= a-541*D) & (t+36*M <= a-D) & (data[:, 7] > 0))
        d = data[indexes, 0]+1
        mask = np.min(p[d[:, None]+np.arange(36), 4], axis=1) > 0
        inputs, d = data[indexes[mask]], d[mask]
        y = labels(p, d)
        signs = np.column_stack((S+d*M, y)).astype("<i8")
        require((model["start"], model["stop"], model["n"], fourth["n"], fourth["start"]) ==
                (a, b, len(d), len(d), a) and model["training_sha256"] == sha256(signs.tobytes()).hexdigest()
                and model["positives"] == y.sum(axis=0).tolist()
                and model["first_d"] == signs[0, 0] and model["last_d"] == signs[-1, 0]
                and model["gap_min"] == (a-signs[-1, 0])//M-36 >= 1440, "train keys and maturity")
        subset = calls[calls.d.between(a, b-1)]
        test = data[((subset.h-S)//(5*M)).to_numpy()]
        x, xx = vector(p, inputs), vector(p, test)
        require((subset.block == a).all(), "forecast clock")
        scores = {}
        errors = []
        for tag, width, col in [("First", 15, 0), ("Close", 15, 2), ("Base", 10, 0), ("CloseBase", 10, 2)]:
            frozen = fourth["fit"] if tag == "CloseBase" else model["fits"][tag]
            z, fit, diff = refit(x[:, :width], y[:, col:col+2], xx[:, :width], frozen)
            scores[tag] = np.sign(z)
            require(np.array_equal(z, subset["z_"+tag]), ("rounded scores", a, tag))
            errors.append(diff)
            if tag == "First":
                new_weights = fit
        if previous is None:
            z = np.zeros(len(subset), dtype=int)
            require((subset.prior_block == 0).all(), "absent older fit")
        else:
            old, (m, s, coef) = previous
            require((subset.prior_block == old).all(), "prior fit")
            v = expit(coef[0]+np.clip((xx-m)/s, -4, 4) @ coef[1:])
            z = np.rint(1e8*(v[:, 0]-v[:, 1])).astype(int)
        require(np.array_equal(z, subset.z_Prior), "older score")
        scores["Prior"] = np.sign(z)
        scores["Agree"] = np.where(scores["Prior"] == scores["First"], scores["First"], 0)
        previous = a, new_weights
        for name, col in (("Q", 4), ("P", 1)):
            scores["With"+name] = np.sign(test[:, col])
            scores["Against"+name] = -scores["With"+name]
        scores.update(Long=np.ones(len(test)), Short=-np.ones(len(test)),
                      Fade15=-np.sign(xx[:, 2]), Fade60=-np.sign(xx[:, 3]))
        for name, v in scores.items():
            require(np.array_equal(v, subset[name]), (name, a))
        rows.append(dict(block=a, n=len(y), test=len(test), gap=model["gap_min"],
                         heads=8, exact_signs=len(test)*len(scores), max_abs_error=max(errors)))
    return rows


def run(bars, flow, output):
    grid = np.load(flow/"grid.npy", mmap_mode="r", allow_pickle=False)
    p = np.load(bars/"perp.npy", mmap_mode="r", allow_pickle=False)
    calls = pd.read_csv(HERE/"lock/calls.csv").merge(pd.read_csv(HERE/"transfer/extra.csv"),
                    on=["clock", "d", "block"], how="outer", validate="one_to_one").sort_values(["d", "clock"])
    screen = pd.read_csv(HERE/"lock/screen.csv.gz")
    require(not calls.isna().any().any() and calls.clock.isin(["Q", "P"]).all(), "join")
    count = {name: replay(grid, calls, screen, name) for name in ("Q", "P")}
    report = audit_blocks(p, grid, calls)
    write(output, dict(count=count, checked_slots=len(screen), heads=sum(r["heads"] for r in report),
                       sign_cells=sum(r["exact_signs"] for r in report), blocks=report, errors=0))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
