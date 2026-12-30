"""Train on mature historical labels, predict every fixed slot. No test receipts are read."""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from margin_clock import clock, model
from margin_clock.common import (M, START, SIZE, CUTS, check, write_json, save, filehash,
                                 perp, positions, digest)
from . import feed

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ORIGIN = (feed.LOW*1000-START)//M
GROUPS = {0: ("USD", "Raw", "FX", "Local", "Match"), 5: ("Slow",), 10080: ("Week",)}
G_NAMES = ["gap", "change15", "change60"]
OFFSETS = np.array([0, 15, 60])


def verify(*stages):
    for s in stages:
        for line in (HERE/(s+".sha256")).read_text().splitlines():
            h, f = line.split("  ", 1)
            path = (HERE/f).resolve()
            check(path.is_relative_to(ROOT) and filehash(path) == h, ("digest", f))


def data(bars, source, archive):
    p, m = perp(bars), positions(source)
    hashes = json.loads((ROOT/"onset_clock/months.json").read_text())["hashes"]
    check(filehash(bars/"spot.npy") == hashes["spot.npy"], "spot history")
    s = np.load(bars/"spot.npy", allow_pickle=False, mmap_mode="r")
    check(s.shape == (SIZE, 7) and s.dtype == np.dtype("<i8"), "spot layout")
    for name in ("feed.json", "pages.csv"):
        check(filehash(archive/name) == filehash(HERE/"source"/name), ("Bitstamp", name))
    u = np.load(archive/"dollar.npy", mmap_mode="r", allow_pickle=False)
    spec = json.loads((archive/"feed.json").read_text())
    check(u.shape == (feed.GRID, 2, 2) and u.dtype == np.dtype("<i8") and
          digest(u.tobytes()) == spec["grid"], "dollar grid")
    return p, s, m, u


def last_active(u):
    return np.maximum.accumulate(np.where(u[:, 1, 1] > 0, np.arange(len(u)), -1))


def stamps(u, last, d, lag):
    # d denotes the minute starting at the alarm. A close at d cannot be used.
    h = (d-1-lag)//5*5
    edges = h[:, None]-OFFSETS
    i = (edges-ORIGIN)//5-1
    check(i.min() >= 0 and i.max() < len(u), "dollar bounds")
    j = last[i]
    check((j <= i).all() and (edges < d[:, None]-lag).all(), "as-of")
    fx = (j >= 0) & (i-j <= 6)
    return edges, i, j, fx


def quotes(p, s, u, last, d, lag):
    e, i, j, fx = stamps(u, last, d, lag)
    btc = u[i, 0, 1] > 0
    local = (s[e-1, 4] > 0) & (p[e-1, 4] > 0)
    ok = (btc & fx & local).all(axis=1)
    vals = dict(btc=u[i, 0, 0], fx=np.where(fx, u[j.clip(min=0), 1, 0], 0),
                spot=s[e-1, 3], perp=p[e-1, 3])
    check(all((v[ok] > 0).all() for v in vals.values()), "positive price")
    info = dict(edge=START+M*e, fx_age=np.where(fx, 5*(i-j), -1),
                btc_ok=btc.astype(int), local_ok=local.astype(int), **vals)
    raw = 1e4*np.log((100/feed.UNIT)*vals["btc"][ok]/vals["perp"][ok])
    dollar = -1e4*np.log(vals["fx"][ok]/feed.UNIT)
    coin = 1e4*np.log(vals["spot"][ok]/vals["perp"][ok])

    def transform(v):
        a, b, c = v.T
        return np.column_stack((a, a-b, a-c))

    gaps = dict(USD=transform(raw+dollar), Raw=transform(raw), FX=transform(dollar),
                Local=transform(coin), Match=np.empty((int(ok.sum()), 0)))
    gaps.update(Slow=gaps["USD"], Week=gaps["USD"])
    return ok, gaps, info


def record(k, lag, labels, idx, ok, info):
    rows = dict(block=k, lag=lag, first=int(START+M*idx[ok][0]),
                last=int(START+M*idx[ok][-1]), gap_minutes=int((k-START)//M-idx[ok][-1]-36),
                base=len(ok), n=int(ok.sum()), long=int(labels[ok, 0].sum()),
                short=int(labels[ok, 1].sum()))
    check(rows["gap_minutes"] >= 1440 and rows["first"] >= k-541*1440*M, "purge")
    stamp = np.column_stack((START+idx[ok]*M, labels[ok])).astype("<i8")
    return dict(**rows, missing_btc=int((info["btc_ok"] == 0).any(axis=1).sum()),
                missing_fx=int((info["fx_age"] < 0).any(axis=1).sum()),
                missing_local=int((info["local_ok"] == 0).any(axis=1).sum()),
                cases=digest(stamp.tobytes()))


def stack(bars, margin, i):
    b = model.base_x(bars, i)
    return b, model.extended(b, margin, i, 5)


def frozen():
    calls = pd.read_csv(ROOT/"receipt_path/lock/calls.csv")
    prior = pd.read_csv(ROOT/"margin_clock/locked/calls.csv").query("age==5")
    t = calls.merge(prior, on=["window", "month", "block", "d", "b", "arm", "B", "X", "fade"],
                    validate="one_to_one")
    check(len(t) == len(calls) == 1084 and t.d.equals(calls.d) and (t.margin == 1).all(), "roster")
    check((t.d.diff().dropna() > 0).all() and (t.d % M == 0).all(), "time")
    return t[[*calls.columns, "score_X", "score_B"]].copy()


def fit_block(k, p, s, m, u, last, eligible, calls):
    split = (k-START)//M
    train = model.clean_training_rows(p, eligible, split)
    labels = model.target(p, train)
    old = pd.read_csv(ROOT/"margin_clock/locked/training.csv")
    anchor = old[(old.age == 5) & (old.block == k)].iloc[0]
    stamp = np.column_stack((START+M*train, labels)).astype("<i8")
    check(digest(stamp.tobytes()) == anchor.cases and train[-1]+36 <= split-1440, "training cases")
    d = (calls.d.to_numpy()-START)//M
    check(train.max()+36 <= d.min()-1440 and (calls.b == calls.d-5*M).all(), "separation")
    (b, x), (b_test, x_test) = stack(p, m, train), stack(p, m, d)
    fits = dict(B=model.estimate(b, labels), X=model.estimate(x, labels))
    for key, features in [("B", b_test), ("X", x_test)]:
        old_score = model.score(features, fits[key])
        check(np.array_equal(old_score, calls["score_"+key]) and
              np.array_equal(np.sign(old_score), calls[key]), (key, "reproduce scores"))
    entries = pd.DataFrame(x_test, columns=model.X_NAMES).assign(d=calls.d.to_numpy())
    frames, meta = [], []
    for lag, keys in GROUPS.items():
        ok, a, evidence = quotes(p, s, u, last, train, lag)
        use, v, details = quotes(p, s, u, last, d, lag)
        facts = record(k, lag, labels, train, ok, evidence)
        meta.append(dict(**facts, test=len(d), usable=int(use.sum())))
        calls["source_"+str(lag)] = use.astype(int)
        frames.append(pd.DataFrame(dict(d=np.repeat(calls.d.to_numpy(), 3), lag=lag,
                                        ago=np.tile(OFFSETS, len(d)), use=np.repeat(use*1, 3),
                                        **{n: r.ravel() for n, r in details.items()})))
        for key in keys:
            fit = model.estimate(np.column_stack((x[ok], a[key])), labels[ok])
            fits[key] = fit
            sc = calls.score_X.to_numpy().copy()
            sc[use] = model.score(np.column_stack((x_test[use], v[key])), fit)
            calls["score_"+key] = sc
            calls[key] = np.sign(sc)
    return calls, entries, frames, meta, dict(block=int(k), fits=fits)


def run(bars, source, archive, dest):
    verify("BEFORE", "SOURCE")
    p, s, m, u = data(bars, source, archive)
    roster = frozen()
    d = np.arange(10_200, SIZE, 5, dtype=np.int64)
    valid, narrow = clock.bitcoin(p, d)
    margin, _ = clock.exposure(m, d, 5)
    eligible = d[valid & narrow & margin]
    last = last_active(u)
    forecasts, features, evidence, meta, weights = [], [], [], [], []
    for k, end in zip(CUTS[:-1], CUTS[1:], strict=True):
        c = roster[roster.block == k].copy()
        check(c.d.between(k, end-1).all(), "block")
        r, x, f, t, w = fit_block(k, p, s, m, u, last, eligible, c)
        forecasts.append(r)
        features.append(x)
        evidence.extend(f)
        meta.extend(t)
        weights.append(w)
        print("block", k, "train", t[0]["n"], "usable", t[0]["usable"], "/", len(c), flush=True)
    out = pd.concat(forecasts, ignore_index=True)
    check(out[roster.columns].equals(roster), "slots")
    dest.mkdir()
    save(out, dest/"calls.csv")
    save(pd.concat(features, ignore_index=True), dest/"base.csv.gz")
    save(pd.concat(evidence, ignore_index=True), dest/"quotes.csv.gz")
    save(pd.DataFrame(meta), dest/"training.csv")
    write_json(dest/"models.json", dict(B=model.B_NAMES, X=model.X_NAMES, extra=G_NAMES, blocks=weights))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
