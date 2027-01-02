"""Read only authors' forecast times and scores. Freeze signs before opening labels."""
from pathlib import Path
import hashlib
import sys

import duckdb
import numpy as np
import pandas as pd

from data import CUT, EPOCH, M, bars, check, save

HERE = Path(__file__).resolve().parent
HOUR = 60*M
FILES = {"ET": "Extra_trees", "L2": "Logit_L2_ridge"}
PERIODS = {"h1": 1, "h4": 4, "FX": 24, "expand": 24}
MAPPING = {"P": ("h1", "ET"), "R": ("h1", "L2"), "Q": ("h4", "ET"),
           "D": ("FX", "ET"), "E": ("expand", "ET")}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify(root, name):
    for row in (HERE/name).read_text().splitlines():
        expected, filename = row.split()
        check(digest(root/filename) == expected, filename)


def read(root, period, model, labels=False):
    path = root/("oos_"+period)/(FILES[model]+"_pred.parquet")
    cols = "epoch_ms(timestamp_utc) as hour, p"
    if labels:
        cols += ", y, fold, fwd_ret"
    d = duckdb.execute("select "+cols+" from read_parquet(?) order by 1", [str(path)]).df()
    check(d.hour.is_unique and d.hour.mod(HOUR).eq(0).all() and
          d.p.between(0, 1).all(), "score time or range")
    return d.set_index("hour")


def strong(p):
    # 90 full days, current timestamp excluded. Include ties at the 65th highest.
    distance = np.abs(p-.5)
    history = np.lib.stride_tricks.sliding_window_view(distance, 2161)
    limit = np.partition(history[:, :-1], -65, axis=1)[:, -65]
    return history[:, -1] >= limit


def probability(paper):
    hours = np.arange(CUT[4]-2160*HOUR, CUT[-1], HOUR)
    streams = {arm: read(paper, *spec).p.reindex(hours) for arm, spec in MAPPING.items()}
    frame = pd.DataFrame(streams)
    check(frame.notna().all().all(), "incomplete archive")
    frame["L"] = frame.P.shift()
    selected = strong(frame.P.to_numpy())
    return frame.iloc[2160:].copy(), selected


def signs(p):
    return np.where(p > .5, 1, -1)


def pools(signal, select):
    prior = pd.read_csv(HERE/"source/lc09_calls.csv")
    inside = pd.read_csv(HERE/"source/lc10_calls.csv")
    yield "J", prior.loc[prior.J == 1, ["t", "j"]].rename(columns={"j": "O"})
    yield "X", inside.loc[inside.I == 1, ["t", "x"]].rename(columns={"x": "O"})
    yield "H", pd.DataFrame({"t": signal.index.to_numpy()})
    yield "K", pd.DataFrame({"t": signal.index.to_numpy()[select]})


def main(folder, paper, out):
    verify(paper, "PAPER.sha256")
    verify(HERE, "INPUT.sha256")
    prob, select = probability(paper)
    spot = bars(folder, "spot")
    h = (prob.index.to_numpy()-EPOCH)//M
    signal = pd.DataFrame(signs(prob), index=prob.index, columns=prob.columns)
    signal["V"] = np.where(spot[h-1, 3] < spot[h-61, 3], 1, -1)
    rows = []
    for name, times in pools(signal, select):
        q = times.assign(pool=name, hour=times.t//HOUR*HOUR)
        q = q.join(signal, on="hour", validate="many_to_one")
        if name in ("H", "K"):
            q["O"] = q.V
        check(q.notna().all().all() and q.t.diff().dropna().ge(HOUR).all(), "bad mapping")
        rows.append(q)
    locked = pd.concat(rows, ignore_index=True)
    check(not locked.duplicated(["pool", "t"]).any(), "duplicate")
    out.mkdir()
    save(locked["pool t hour O P R Q D E L V".split()], out, "locked")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
