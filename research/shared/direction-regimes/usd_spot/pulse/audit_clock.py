"""Alternate as-of joins, tied rolling ranks, sign arithmetic and prefix truncation tests."""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from margin_clock.audit_lock import BLOCKS, ORIGIN, MINUTE, factors, independent_prices, require
from ..audit_fit import HERE, exchange, join
from ..audit_support import score

P = HERE/"pulse"


def prefixes(p, s, m, dollar, history):
    from .clock import clock
    # Rolling tests include only data up to the last eligible decision of each prefix.
    first = (pd.Timestamp("2022-05-30", tz="UTC").value//10**6-ORIGIN)//MINUTE
    u = np.load(dollar/"dollar.npy", allow_pickle=False, mmap_mode="r")
    cuts = pd.date_range("2024-03", periods=6, freq="6MS", tz="UTC").as_unit("ms").asi8
    for t in cuts:
        d = (t-ORIGIN)//MINUTE+1
        reduced = clock(p[:d], s[:d], m[:d-4], u[:(d-first)//5], stop=d+1)
        pd.testing.assert_frame_equal(history[history.d <= t+MINUTE], reduced, check_dtype=False, check_exact=True)
    return len(cuts)


def run(bars, source, cache, dollar, dest):
    p, s, m = [np.load(path, allow_pickle=False, mmap_mode="r") for path in
               [bars/"perp.npy", bars/"spot.npy", source/"positions.npy"]]
    venues, _ = exchange(cache)
    history = pd.read_csv(P/"lock/screen.csv.gz")
    alerts = pd.read_csv(P/"lock/signals.csv")
    grid = pd.date_range("2023-08-03 00:01", "2026-12-01", freq="5min", tz="UTC").as_unit("ms").asi8
    require(grid[0] == BLOCKS[0]-120*86_400_000+MINUTE, "calendar")
    idx = (grid-ORIGIN)//MINUTE
    features, quiet = independent_prices(p)
    recent = pd.Series(p[:, 4]).rolling(61).min().to_numpy()[idx-1] > 0
    usable = pd.Series(m.min(axis=1)).rolling(61).min().to_numpy()[idx-5] >= 0
    valid, v, _ = join(venues, idx, p, s, 0)
    ok = quiet[idx-1] & usable & valid
    measure = np.full(len(idx), np.nan)
    measure[valid] = np.rint(10000*np.abs(v["USD"][:, 1]))
    measure[~ok] = np.nan
    # Include the present row, then take it out of the competitor count.
    roll = pd.Series(measure).rolling(120*288+1, min_periods=1)
    size = roll.count().to_numpy()
    place = roll.rank(method="max", ascending=False).to_numpy()
    active = grid >= BLOCKS[0]
    require(np.array_equal(grid[active], history.d), "grid")
    for key, expected in [("magnitude", np.where(ok, measure, -1)), ("eligible", ok),
                          ("history", np.where(ok, size-1, -1)), ("ge", np.where(ok, place-1, -1))]:
        require(np.array_equal(expected[active], history[key]), key)
    sent, past, reasons = [], 0, []
    for i in np.flatnonzero(active):
        t = grid[i]
        if not recent[i]:
            why = "bar"
        elif not quiet[idx[i]-1]:
            why = "range"
        elif not usable[i]:
            why = "position"
        elif not valid[i]:
            why = "price"
        elif size[i] < 4097:
            why = "warmup"
        elif measure[i] == 0:
            why = "flat"
        elif place[i] > 120:
            why = "rank"
        elif t+41*MINUTE > (BLOCKS[-2] if t < BLOCKS[-2] else BLOCKS[-1]):
            why = "edge"
        elif t < past+60*MINUTE:
            why = "cool"
        else:
            why = "send"
            sent.append(i)
            past = t
        reasons.append(why)
    require(np.array_equal(reasons, history.reason) and np.array_equal(grid[sent], alerts.d), "roster")
    require(np.array_equal(grid[sent]-MINUTE, alerts.h), "boundary")
    np.testing.assert_array_equal(alerts.month, pd.to_datetime(grid[sent], unit="ms", utc=True).strftime("%Y-%m"))
    np.testing.assert_array_equal(alerts.window, np.where(grid[sent] < BLOCKS[-2], "primary", "recent"))
    labels = ["Lead", "RawLead", "FxLead", "LocalLead"]
    loc = np.searchsorted(np.flatnonzero(valid), sent)
    for key, alias in zip(labels, ["USD", "Raw", "FX", "Local"], strict=True):
        z = np.rint(v[alias][loc, 1]*1e4)
        require(np.array_equal(np.sign(z), alerts[key]), key)
        if alias == "USD":
            require(np.array_equal(z, alerts.z) and np.array_equal(np.sign(-z), alerts.Reverse), "net gap")
    require((alerts.Long == 1).all() and (alerts.Short == -1).all(), "constant")
    selected = idx[sent]
    labels = factors(m, features, selected, 5)
    specs = json.loads((HERE/"lock/models.json").read_text())["blocks"]
    for block, k in enumerate(BLOCKS[:-1]):
        part = (grid[sent] >= k) & (grid[sent] < BLOCKS[block+1])
        d = selected[part]
        require((alerts.block[part] == k).all() and
                np.array_equal(alerts.Fade[part], np.sign(p[d-61, 3]-p[d-1, 3])), "old block")
        x = labels[part]
        for key, a in [("B", x[:, :9]), ("X", x), ("USD", np.c_[x, v["USD"][loc[part]]])]:
            alternate = score(a, specs[block]["fits"][key])
            require(np.array_equal(np.sign(alternate), alerts[key][part]), key)
    cuts = prefixes(p, s, m, dollar, history)
    result = dict(prefixes=cuts, times=len(history), eligible=int(ok[active].sum()), warmup=int((~active).sum()),
                  issued=len(sent), predictions=len(sent)*11, errors=0)
    with dest.open("x") as f:
        print(json.dumps(result, indent=2, sort_keys=True), file=f)
    print(result)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
