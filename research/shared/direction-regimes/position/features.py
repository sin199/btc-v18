"""Time indexed features. Does not read the execution tape, outcomes or grade tables."""
import numpy as np
import pandas as pd

from near.archive import check, pinned
from near.inputs import MIN, DAY
from first_move import train as parent
from premium.files import WINDOWS, EDGES, START, END, require_files
from .data import ORIGIN, STEP, read

START_TEST = WINDOWS["primary"][0]
INPUT = ["strength", "r15", "f15", "r1", "f1", "r30", "f30"]
INTERACT = ["oi", "oi_ret", "oi_flow"]
RATIOS = ["crowd", "accounts_gap", "size_gap"]
ALL = INPUT + INTERACT + RATIOS
CONTROL = ["long", "short", "move15", "reverse15", "move1", "reverse1",
           "flow", "reverse_flow", "gap", "reverse_gap"]
SPECS = {"C": INPUT, "M": INPUT + INTERACT, "X": ALL}
SHIFT = {"X": 0, "L": 15, "Z": 1440}


def original():
    """The signed scores stored in out-of-time forecasts, including unselected training clocks."""
    require_files("LOCK")
    h = pd.read_csv(pinned("locked/calls.csv.gz"), usecols=["t", "G"]).rename(columns={"G": "orig"})
    p = pd.read_csv(parent.OLD/"premium/locked/actions.csv.gz", usecols=["t", "P"]).rename(columns={"P": "orig"})
    check((h.t % (30*MIN) == 0).all() and (p.t % (15*MIN) == 7*MIN).all(), "clock phase")
    full = pd.concat([h, p], ignore_index=True)
    check(full.t.is_unique and full.t.max() < END, "signed forecasts")
    return full


def attach(table, historical):
    f = table.merge(historical, on="t", how="left", validate="1:1")
    f["orig"] = f.orig.fillna(0).astype("int64")
    if "O" in f:
        check(f.O.eq(np.sign(f.orig)).all() and f.O.abs().eq(1).all(), "wrong direction")
    else:
        f["O"] = np.sign(f.orig)
    return f


def clocks():
    parent.verify("LOCK")
    base = original()
    root = parent.ROOT / "locked"
    tr = pd.read_csv(root/"training.csv.gz", usecols=["panel", "block", "t", "E3", "E6"])
    tr = attach(tr[tr.block >= START_TEST], base)
    te = pd.read_csv(root/"votes.csv.gz", usecols=["panel", "window", "block", "t", "O"])
    te = attach(te[te.block >= START_TEST], base)
    check(len(tr) == 51104 and len(te) == 1720, "frozen universe")
    check((tr.t + 37*MIN <= tr.block - DAY).all(), "label purging")
    for block, stop in zip(EDGES[4:-1], EDGES[5:], strict=True):
        lower = (pd.Timestamp(block, unit="ms") - pd.DateOffset(months=4)).value // 1000000
        check(tr[tr.block == block].t.min() >= lower, "training start")
        check(te[te.block == block].t.between(block, stop-1).all(), "test boundary")
    check(set(te.block) == set(tr.block) == set(EDGES[4:-1]), "six holdouts")
    for _, g in te.groupby("panel"):
        check(g.t.diff().dropna().ge(60*MIN).all(), "original cooldown")
    return tr, te


def interval(x):
    v, buys = x[:, :, 4].sum(axis=1), x[:, :, 5].sum(axis=1)
    p = x[:, 0, 0]
    return (x[:, -1, 3]-p)*10000/p, (2*buys-v)/np.maximum(1, v)


def features(bars, data, rows, lag=0):
    """Read only minute bars ending by T+60s and snapshots stamped up to floor5(T-10m)-lag."""
    check(lag in SHIFT.values(), "unregistered shift")
    t, d = rows.t.to_numpy(), rows.O.to_numpy()
    a = ((t - 10*MIN)//STEP)*STEP - lag*MIN
    i, b, k = (t-START)//MIN, (a-START)//MIN, (a-ORIGIN)//STEP
    check(len(i) > 0 and (t % MIN == 0).all(), "minute clocks")
    check(i.min() >= 15 and i.max() < len(bars) and b.min() >= 30 and (b < i).all(), "price window")
    check(k.min() >= 6 and k.max() < len(data) and (a <= t-10*MIN).all(), "metrics window")
    latest = bars[i[:, None] + np.arange(-15, 1)]
    past = bars[b[:, None] + np.arange(-30, 0)]
    obs = data[k[:, None] + np.arange(-6, 1), :4]
    complete = np.isfinite(obs).all(axis=(1, 2)) & (obs > 0).all(axis=(1, 2))
    ok = (past[:, :, 4] > 0).all(axis=1)
    check((latest[:, :, 4] > 0).all(), "known minute input missing")
    good = complete & ok
    r15, f15 = interval(latest[:, :-1])
    r1, f1 = interval(latest[:, -1:])
    r30, f30 = interval(past)
    safe = np.where(complete[:, None, None], obs, np.nan)
    u = np.log(safe[:, -1, 0]/safe[:, 0, 0])
    q = (safe[:, :, 1:]-1)/(safe[:, :, 1:]+1)
    counts, positions, global_counts = (q[:, -1] - q[:, 0]).T
    columns = [np.abs(rows.orig.to_numpy())*1e-8, d*r15, d*f15, d*r1, d*f1, d*r30, d*f30,
               u, d*r30*u, d*f30*u, d*global_counts, d*(counts-global_counts), d*(positions-counts)]
    frame = rows.reset_index(drop=True).copy()
    frame["asof"] = a
    frame["prices"] = ok.astype(int)
    frame["metrics"] = complete.astype(int)
    frame["ok"] = good.astype(int)
    frame[ALL] = np.column_stack(columns)
    # A genuinely available price-only comparison does not require valid positioning data.
    frame["long"], frame["short"] = 1, -1
    for name, v in [("move15", r15), ("move1", r1), ("flow", np.where(ok, f30, 0)),
                    ("gap", np.where(complete, positions-counts, 0))]:
        frame[name] = np.sign(v).astype(int)
        frame["reverse_" + name if name in ("gap", "flow") else name.replace("move","reverse")] = -frame[name]
    check(np.isfinite(frame.loc[good, ALL]).all().all(), "nonfinite feature")
    return frame


def build(cache, market):
    tr, te = clocks()
    raw, _ = read(cache)
    bars = parent.candles(market)
    train = features(bars, raw, tr)
    live = {key: features(bars, raw, te, lag) for key, lag in SHIFT.items()}
    return train, live
