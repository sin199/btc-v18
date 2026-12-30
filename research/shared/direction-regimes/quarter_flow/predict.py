"""Freeze both independent calendars and time-ordered heads before joining any receipt prices."""
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from margin_clock.clock import rank, cool
from margin_clock.common import (M, START, PRIMARY, RECENT, END, CUTS, check, perp, save, write_json)
from margin_clock.model import B_NAMES, base_x, estimate, prior_total, score, target
from .flow import read_grid, verify

BASIC = [*B_NAMES, "P"]
EXTRA = ["UM", "CM", "Q", "Q_minus_P", "abs_Q_r15"]
RULES = ["First", "Base", "Close", "WithQ", "AgainstQ", "WithP", "AgainstP",
         "Fade15", "Fade60", "Long", "Short"]
CALENDARS = ("Q", "P")
MIN_WARM, LIMIT = 4096, 150
PMIN, RMIN, LAST = [(x-START)//M for x in (PRIMARY, RECENT, END)]


def reasons(d, z, n, ge):
    edge = np.where(d < RMIN, RMIN, LAST)
    state = np.select([d+41 > edge, n < MIN_WARM, z == 0, ge >= LIMIT],
                      ["end", "warm", "zero", "rank"], default="cool")
    j = np.flatnonzero((state == "cool") & (d >= PMIN))
    state[j[cool(d[j])]] = "send"
    return state


def select(grid, arm):
    ok = grid.ok.to_numpy() == 1
    d = grid.h.to_numpy()+1
    z = grid[arm.lower()].to_numpy()
    n, ge = rank(d[ok], z[ok])
    a = np.select([grid.bar.eq(0), grid.quiet.eq(0)], ["bar", "wide"], default="missing")
    a[ok] = reasons(d[ok], z[ok], n, ge)
    idx = np.flatnonzero(a == "send")
    check((np.diff(d[idx]) >= 60).all() and (z[idx] != 0).all(), "session clock")
    pack = grid.loc[idx, ["h", "p", "u", "c", "q"]].copy()
    live = np.flatnonzero(ok)
    lookup = np.searchsorted(live, idx)
    pack["clock"] = arm
    pack["n"] = n[lookup]
    pack["ge"] = ge[lookup]
    evidence = np.full(len(d), -1, dtype=np.int32)
    evidence[ok] = ge
    return pack, a, evidence


def first(p, r):
    """First one-sided touch, measured in full minute bins from the entry open."""
    price = p[r, 0]
    idx = r[:, None]+np.arange(30)
    up = 500*p[idx, 1] >= 501*price[:, None]
    down = 500*p[idx, 2] <= 499*price[:, None]
    side = up.astype(np.int8)-down.astype(np.int8)
    # For no-hit paths argmax returns 0 and both sides in that column are false.
    return side[np.arange(len(r)), np.argmax(up | down, axis=1)]


def heads(p, d):
    a, b = first(p, d+2), first(p, d+5)
    y = np.column_stack([(a == 1) & (b == 1), (a == -1) & (b == -1)]).astype(float)
    return y, target(p, d)


def features(p, frame):
    h = frame.h.to_numpy()
    x = base_x(p, h)
    v, u, c, q = [frame[k].to_numpy()/10000 for k in ("p", "u", "c", "q")]
    return np.column_stack((x, v, u, c, q, q-v, np.abs(q)*x[:, 2]))


def train_frame(p, grid, start):
    end = (start-START)//M - 1440
    h = grid.h.to_numpy()
    valid = (grid.ok.to_numpy() == 1) & (h+1 >= end-540*1440) & (h+1+36 <= end)
    j = np.flatnonzero(valid)
    rows = grid.iloc[j]
    d = rows.h.to_numpy()+1
    complete = prior_total(p[:end, 4] > 0, d+36, 36) == 36
    return rows.iloc[np.flatnonzero(complete)]


def predict(p, grid, roster, start, stop):
    train = train_frame(p, grid, start)
    d = train.h.to_numpy()+1
    t = START+d*M
    check(len(d) and t[-1]+36*M <= start-1440*M, "training boundary")
    local = p[:(start-START)//M-1440]
    y, close = heads(local, d)
    x = features(local, train)
    specs = {"First": estimate(x, y), "Base": estimate(x[:, :len(BASIC)], y),
             "Close": estimate(x, close)}
    key = np.column_stack((t, y, close)).astype("<i8")
    info = dict(start=start, stop=stop, n=len(t), first_d=int(t[0]), last_d=int(t[-1]),
                gap_min=int((start-t[-1])//M-36), training_sha256=sha256(key.tobytes()).hexdigest(),
                positives=key[:, 1:].sum(axis=0).tolist(), fits=specs)
    select_block = roster.d.between(start, stop-1)
    part = roster.loc[select_block].copy()
    if not len(part):
        return info, part
    full = features(p, part)
    part["block"] = start
    for name, fit in specs.items():
        strength = score(full[:, :len(BASIC)] if name == "Base" else full, fit)
        part["z_"+name] = strength
        part[name] = np.sign(strength)
    for which in ("P", "Q"):
        part["With"+which] = np.sign(part[which.lower()])
        part["Against"+which] = -part["With"+which]
    part["Fade15"], part["Fade60"] = -np.sign(full[:, 2]).astype(int), -np.sign(full[:, 3]).astype(int)
    part["Long"], part["Short"] = 1, -1
    return info, part


def run(bars, flow, dest):
    verify("ORIGIN", "INPUT", "FLOW", "GRID", "ENGINE")
    grid, prices = read_grid(flow), perp(bars)
    stages, ranks, entries = {}, {}, []
    for arm in CALENDARS:
        emitted, stages[arm], ranks[arm] = select(grid, arm)
        entries.append(emitted)
    time = START+(grid.h+1)*M
    window = np.where(time < RECENT, "primary", "recent")
    screen = pd.DataFrame(dict(d=time, window=window, Q=stages["Q"], P=stages["P"],
                               ge_Q=ranks["Q"], ge_P=ranks["P"]))
    screen = screen.loc[time >= PRIMARY]
    panel = pd.concat(entries).sort_values(["h", "clock"], ignore_index=True)
    panel["d"] = START+(panel.h+1)*M
    panel["window"] = np.where(panel.d < RECENT, "primary", "recent")
    panel["month"] = pd.to_datetime(panel.d, utc=True, unit="ms").dt.strftime("%Y-%m")
    blocks, parts = [], []
    for a, b in zip(CUTS[:-1], CUTS[1:], strict=True):
        spec, calls = predict(prices, grid, panel, a, b)
        blocks.append(spec)
        parts.append(calls)
        print(a, spec["n"], "train", len(calls), "test", flush=True)
    signals = pd.concat(parts, ignore_index=True)
    check(signals.d.equals(panel.d) and signals[RULES].isin([-1, 0, 1]).all().all(), "all signals")
    signals["h"] = START+signals.h*M
    reasons = screen.melt(id_vars=["window"], value_vars=list(CALENDARS),
                          var_name="clock", value_name="reason")
    counts = reasons.groupby(["window", "clock", "reason"]).size().rename("rows").reset_index()
    dest.mkdir()
    save(screen, dest/"screen.csv.gz")
    save(counts, dest/"counts.csv")
    save(signals, dest/"calls.csv")
    write_json(dest/"models.json", dict(basic=BASIC, extra=EXTRA, blocks=blocks))
    print(signals.groupby(["window", "clock", "First"]).size().to_string())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
