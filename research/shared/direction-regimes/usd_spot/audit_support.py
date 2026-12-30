"""Independent rolling features and as-of matches. Validate every sign before grouping."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from margin_clock.audit_lock import BLOCKS, MINUTE, ORIGIN, factors, independent_prices
from .audit_fit import HERE, ROOT, exchange, join, require, GROUPS


def score(x, param):
    a = (x-np.array(param["mean"]))/np.array(param["scale"])
    a = np.c_[np.ones(len(x)), np.maximum(-4, np.minimum(a, 4))]
    # sigmoid(z) = (1 + tanh(z/2)) / 2
    values = np.tanh((a@np.asarray([param["up"], param["down"]]).T)/2)
    return np.rint((values[:, 0]-values[:, 1])*50_000_000).astype(np.int64)


def run(bars, margin, cache, table, dest):
    p, s, m = [np.load(path, mmap_mode="r", allow_pickle=False) for path in
               [bars/"perp.npy", bars/"spot.npy", margin/"positions.npy"]]
    venues, _ = exchange(cache)
    us = pd.read_csv(ROOT/"index_gap/rank-lock/decisions.csv.gz", usecols=["t", "passed"])
    px, quiet = independent_prices(p)
    valid = pd.Series(np.min(m, axis=1)).rolling(61).min().ge(0).to_numpy()
    data = (us.t.to_numpy()+MINUTE-ORIGIN)//MINUTE
    require((data > 60).all() and (data < len(p)).all(), "range")
    eligible = valid[data-5] & quiet[data-1]
    ts = us.t.to_numpy()+MINUTE
    coeff = json.loads((HERE/"lock/models.json").read_text())["blocks"]
    chunks = []
    signs = ["X", "B", "fade", "Match", "USD", "Raw", "FX", "Local", "Week", "Slow"]
    for b in range(6):
        option = coeff[b]["fits"]
        pick = eligible & (np.searchsorted(BLOCKS, ts, side="right") == b+1)
        idx = data[pick]
        x = factors(m, px, idx, 5)
        frozen = score(x, option["X"])
        rows = dict(d=ts[pick], X=np.sign(frozen), B=np.sign(score(x[:, :9], option["B"])),
                    fade=np.sign(p[idx-61, 3]-p[idx-1, 3]), strength=np.abs(frozen))
        for lag, keys in GROUPS:
            use, features, _ = join(venues, idx, p, s, lag)
            if lag == 0:
                rows["source_0"] = use.astype(int)
            for key in keys:
                value = frozen.copy()
                value[use] = score(np.c_[x[use], features[key]], option[key])
                rows[key] = np.sign(value)
                if key == "USD":
                    rows["diff"] = np.abs(value-frozen)
        chunks.append(pd.DataFrame(rows))
    out = pd.concat(chunks, ignore_index=True)
    columns = ["d", *signs, "source_0"]
    data_hash = lambda z: sha256(z[columns].to_numpy(dtype="<i8").tobytes()).hexdigest()
    require(np.array_equal(out.d, ts[eligible]), "eligible rows")
    # Recreate cooldown from passed timestamps, resetting only at the recent boundary.
    sent = set()
    for win in [ts < BLOCKS[-2], ts >= BLOCKS[-2]]:
        last = -1
        for d in ts[win & (us.passed.to_numpy() == 1)]:
            if d-last >= 60*MINUTE:
                sent.add(d)
                last = d
    locked = pd.read_csv(HERE/"lock/calls.csv")
    cases = pd.read_csv(table)
    for r in cases.to_dict(orient="records"):
        name = r["stage"]
        inside = (ts < BLOCKS[-2]) if r["window"] == "primary" else (ts >= BLOCKS[-2])
        if name in ("P", "J"):
            sub = locked[locked.Swap.eq(1) & locked.arm.eq(name)]
            inside &= np.isin(ts, sub.d)
        elif name == "cooldown":
            inside &= np.isin(ts, list(sent))
        elif name != "all":
            inside &= us.passed.to_numpy() == int(name == "passed")
        z = out[out.d.isin(ts[inside])]
        require(r["signs"] == data_hash(z), (name, "direction digest"))
        require(len(z) == r["valid"] and inside.sum() == r["total"] and
                r["missing"] == inside.sum()-len(z) and r["usable"] == z.source_0.sum(), "support")
        require((z[signs].nunique(axis=1) > 1).sum() == r["any"], "union")
        for tag in signs[1:]:
            require((z.X != z[tag]).sum() == r[tag], "vote")
        for col, name in [("strength", "X_median_pp"), ("diff", "shift_median_pp")]:
            require(abs(np.median(z[col])*1e-6-r[name]) < 1.1e-6, name)
    report = dict(all_times=len(ts), eligible=len(out), groups=len(cases), sign_checks=len(out)*len(signs),
                  digest=data_hash(out), errors=0)
    with dest.open("x") as f:
        print(json.dumps(report, indent=2, sort_keys=True), file=f)
    print(report)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
