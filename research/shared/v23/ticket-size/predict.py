"""LC07. Fit original short and long error models on past out-of-time forecasts."""
from pathlib import Path
import hashlib
import sys

import numpy as np
import pandas as pd

from data import CUT, DAY, M, EPOCH, FIRST, bars, quotes, source, check, save
from events import FEATURES, pool

HERE = Path(__file__).resolve().parent
KEY = "t block H L e".split()
BASE = list("ADFGUVS")
PLAIN = [*FEATURES, "e", "ap", "am", "bp", "bm"]
EXTRA = [m+x for m in ("perp_", "spot_") for x in ("ticket", "mix5", "mix60")]
FULL = PLAIN+EXTRA


def frozen(candidates):
    for line in (HERE/"INPUT.sha256").read_text().splitlines():
        sha, filename = line.split()
        check(hashlib.sha256((HERE/filename).read_bytes()).hexdigest() == sha, filename)
    old = pd.read_csv(HERE/"source/lc05_calls.csv", float_precision="round_trip")
    locked = pd.read_csv(HERE/"source/lc06_calls.csv", usecols=KEY+BASE)
    stream = candidates[candidates.block >= 4].reset_index(drop=True)
    check(len(old) == 12135 and old[KEY].equals(stream[KEY]), "grid mismatch")
    sent = old[old.A == 1].reset_index(drop=True)
    check(len(sent) == 670 and sent[KEY].equals(locked[KEY]), "clock mismatch")
    check(sent.a.equals(locked.A) and sent.b.equals(locked.D), "frozen sides")
    stream[["original", "ap", "am", "bp", "bm"]] = old[["a", "ap", "am", "bp", "bm"]]
    times = locked.loc[locked.block >= 6].copy()
    check(len(times) == 497 and (times.A == -1).sum() == 359, "cohort")
    return stream, times


def ticket(tape, i):
    check(i.min() >= 65 and i.max() <= len(tape), "window bounds")
    ix = i[:, None]+np.arange(-65, 0)
    q, b, c = (tape[ix, k] for k in (4, 5, 6))
    ok = ((q > 0) & (c > 0)).all(axis=1)
    q, c = (np.where(ok[:, None], a, 1) for a in (q, c))
    f = 2*b/q-1

    def average_size(window):
        return q[:, window].sum(axis=1)/c[:, window].sum(axis=1)

    def mix(n):
        w = slice(-n, None)
        return (np.average(f[:, w], axis=1, weights=q[:, w]) -
                np.average(f[:, w], axis=1, weights=c[:, w]))

    ratio = average_size(slice(-5, None))/average_size(slice(None, -5))
    values = np.column_stack([np.log(ratio), mix(5), mix(60)]).round(6)
    values[~ok] = np.nan
    return values


def audit_counts(perp, arc, groups):
    # Read only after forecasting. Diagnostics do not filter rows or change any decisions.
    with np.load(source(arc, FIRST), allow_pickle=False) as data:
        counts = data["count"].astype(np.int64)
        flagged = data["suspect"] != 0
    rows = []
    for name, times in groups.items():
        ix = (times[:, None]-CUT[0])//M+np.arange(-65, 0)
        check(ix.min() >= 0 and ix.max() < len(counts), "count window")
        different = counts != perp[(CUT[0]-EPOCH)//M:, 6]
        unique = np.unique(ix)
        rows.append(dict(group=name, n=len(ix), minutes=len(unique),
                         differing_minutes=different[unique].sum(),
                         affected=different[ix].any(axis=1).sum(),
                         flagged_minutes=flagged[unique].sum(),
                         flagged_windows=flagged[ix].any(axis=1).sum()))
    return pd.DataFrame(rows)


def target(t, original, prices, cutoff):
    check((t < cutoff-7*DAY).all() and (t >= CUT[4]).all(), "embargo")
    index = (t[:, None]-CUT[0])//M+[2, 32, 5, 35]
    check((CUT[0]+(index[:, -1]+1)*M <= cutoff).all(), "unsettled target")
    px = prices[index]
    values = -original*np.sign(px[:, 1::2]-px[:, ::2]).mean(axis=1)
    return np.where((px > 0).all(axis=1), values, np.nan)


def ridge(x, y, test):
    center, sd = x.mean(axis=0), x.std(axis=0)
    sd[sd == 0] = 1
    a = (x-center)/sd
    beta = np.linalg.solve(a.T@a + 0.1*len(x)*np.eye(a.shape[1]), a.T@(y-y.mean()))
    return (((test-center)/sd)@beta+y.mean()).round(10)


def route(original, score, allowed):
    flip = (score > 0.10) & ((allowed == 0) | (original == allowed))
    return np.where(flip, -original, original)


def forecast(q, times, prices):
    fits, parts = [], []
    for k in range(6, 12):
        train = q[(q.t >= CUT[k-2]) & (q.t < CUT[k]-7*DAY)].copy()
        train["y"] = target(train.t.to_numpy(), train.original.to_numpy(), prices, CUT[k])
        test = times.loc[times.block == k].merge(
            q[KEY+list(FEATURES)+["ap", "am", "bp", "bm"]+EXTRA+["complete"]],
            on=KEY, how="left", validate="one_to_one")
        check(test.complete.notna().all(), "missing row")
        test["fallback"] = (~test.complete).astype(int)
        for side in (-1, 1):
            group = train[train.original == side]
            valid = group[group.complete & group.y.notna()]
            check(len(valid) >= 500, "small training group")
            take = (test.A == side) & test.complete
            for name, columns in (("P", PLAIN), ("N", FULL)):
                scores = ridge(valid[columns].to_numpy(), valid.y.to_numpy(),
                               test.loc[take, columns].to_numpy())
                check(np.isfinite(scores).all(), "invalid prediction")
                test.loc[take, name.lower()+"_score"] = scores
                fits.append(dict(block=k, original=side, model=name, features=len(columns),
                                 pool=len(group), n=len(valid), missing_window=(~group.complete).sum(),
                                 missing_label=group.y.isna().sum(), first=valid.t.min(),
                                 last=valid.t.max(), start=CUT[k], predictions=take.sum(),
                                 mean_target=valid.y.mean()))
        parts.append(test)
    r = pd.concat(parts, ignore_index=True)
    check(np.array_equal(r.t, times.t), "coverage")
    for name, score, side in (("P", r.p_score, -1), ("N", r.n_score, -1),
                              ("J", r.n_score, 0), ("R", r.n_score, 1)):
        check(score.isna().equals(r.fallback.eq(1)), "unexpected abstention")
        r[name] = route(r.A, score, side)
    return r[KEY+BASE+list("PNJR")+["p_score", "n_score", "fallback"]], pd.DataFrame(fits)


def main(folder, arc, out):
    perp, spot = bars(folder, "perp"), bars(folder, "spot")
    candidates, grid = pool(perp, spot)
    q, times = frozen(candidates)
    i = (q.t.to_numpy()-EPOCH)//M
    q[EXTRA] = np.column_stack([ticket(data, i) for data in (perp, spot)])
    q["complete"] = np.isfinite(q[FULL].to_numpy()).all(axis=1)
    calls, fits = forecast(q, times, quotes(arc, perp)[0])
    audit = audit_counts(perp, arc, {"stream": q.t.to_numpy(), "issued": times.t.to_numpy()})
    out.mkdir()
    for name, frame in (("calls", calls), ("fit", fits), ("grid", grid), ("count_audit", audit)):
        save(frame, out, name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
