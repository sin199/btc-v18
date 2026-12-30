"""Build causal standardized flow. A historical roll always uses four files of one symbol."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from margin_clock.clock import bitcoin
from margin_clock.common import (M, START, END, SIZE, PRIMARY, RECENT, check, perp, save,
                                 filehash, write_json)
from .source import BAD, HERE, ROOT, ROLLS, schedule, parse, bounds, read_pins

N = 7*24*4
SPAN = (N+1)*15
GAP = -10**12
ORDER = ["h", "p", "u", "c", "q", "bar", "quiet", "ok"]


def verify(*names):
    for stage in names:
        for line in (HERE/(stage+".sha256")).read_text().splitlines():
            code, name = line.split("  ", 1)
            file = (HERE/name).resolve()
            check(file.is_relative_to(ROOT) and filehash(file) == code, ("version", name))


def rounded(net, squares):
    # Round the rational *square root* to nearest, with ties to even.
    # Check the two integer midpoints exactly whenever floating division is close.
    values = np.zeros(len(net), dtype=np.int64)
    good = squares > 0
    f = np.abs(net[good])*10000.0/np.sqrt(squares[good]/N)
    check(np.isfinite(f).all() and (f < 1e10).all(), "flow range")
    near = np.abs(f-np.floor(f)-.5) < 1e-5
    out = np.rint(f).astype(np.int64)
    for i in np.flatnonzero(near):
        k = int(f[i])
        a, b = int(net[good][i]), int(squares[good][i])
        y = 4*N*(a*10000)**2 - b*(2*k+1)**2
        out[i] = k + (y > 0 or (y == 0 and k % 2 == 1))
    values[good] = out*np.sign(net[good])
    values[~good] = GAP
    return values


def pressure(net, h):
    """Minute offsets h are exclusive. The three five-minute phases do not share bins."""
    check(net.dtype == np.dtype("<i8") and (h >= 0).all() and (h <= len(net)).all(),
          "flow input bounds")
    missing = net == BAD
    x = np.r_[0, np.cumsum(np.where(missing, 0, net), dtype=np.int64)]
    holes = np.r_[0, np.cumsum(missing, dtype=np.int64)]
    out = np.full(len(h), GAP, dtype=np.int64)
    valid = (h >= SPAN) & (holes[h] == holes[np.maximum(h-SPAN, 0)])
    for phase in np.unique(h % 15):
        sel = np.flatnonzero(valid & (h % 15 == phase))
        if not len(sel):
            continue
        edges = np.arange(phase, h[sel].max()+1, 15)
        totals = np.diff(x[edges])
        check(int(np.abs(totals).max())**2*N <= np.iinfo(np.int64).max, "sum of squares overflow")
        a = np.lib.stride_tricks.sliding_window_view(totals, N+1)
        history = a[:, :-1]
        square = np.einsum("ij,ij->i", history, history)
        j = (h[sel]-phase)//15-N-1
        check((j >= 0).all() and np.array_equal(edges[j+N+1], h[sel]), "phase grid")
        out[sel] = rounded(a[j, -1], square[j])
    return out


def agree(u, c):
    return np.where((u == GAP) | (c == GAP), GAP,
                    np.where(np.sign(u) == np.sign(c), np.sign(u)*np.minimum(abs(u), abs(c)), 0))


def assemble(cache, bars):
    pins = read_pins(HERE/"inputs/quarters.csv")
    panels = defaultdict(list)
    for job in schedule():
        panels[job.roll, job.market].append(job)
    p = perp(bars)
    h = np.arange(0, SIZE, 5, dtype=np.int64)
    controls = pressure(2*p[:, 5]-p[:, 4], h)
    qf = {}
    for market in ("um", "cm"):
        parts = []
        for roll in ROLLS:
            jobs = panels[roll, market]
            arrays = []
            for job in jobs:
                pin = pins[job.url]
                path = cache/job.name if pin["status"] == "OK" else None
                arr, report = parse(job, path)
                check({a: str(b) for a, b in report.items()} == pin, ("source mismatch", job.name))
                arrays.append(arr)
            a, b = bounds(jobs[1])[0], bounds(jobs[-1])[1]
            offset = (a-bounds(jobs[0])[0])//M
            idx = offset+np.arange(0, (b-a)//M, 5)
            check(all(j.symbol == jobs[0].symbol for j in jobs) and roll.value//10**6 == a,
                  "roll consistency")
            parts.append(pressure(np.concatenate(arrays), idx))
        qf[market] = np.concatenate(parts)
    u, c = qf["um"], qf["cm"]
    q = agree(u, c)
    valid = (q != GAP) & (controls != GAP)
    bar, quiet = np.zeros(len(h), dtype=bool), np.zeros(len(h), dtype=bool)
    enough = h >= 61
    bar[enough], quiet[enough] = bitcoin(p, h[enough])
    return pd.DataFrame(dict(h=h, p=controls, u=u, c=c, q=q, bar=bar.astype(int),
                             quiet=quiet.astype(int), ok=(valid & bar & quiet).astype(int)))


def signature(t):
    return sha256(t[ORDER].to_numpy(dtype="<i8").tobytes()).hexdigest()


def read_grid(folder):
    data = np.load(folder/"grid.npy", mmap_mode="r", allow_pickle=False)
    grid = pd.DataFrame(data, columns=ORDER)
    check(np.array_equal(grid.h, np.arange(0, SIZE, 5)) and data.dtype == np.dtype("<i8"),
          "grid consistency")
    import json
    pin = json.loads((HERE/"inputs/grid.json").read_text())
    check(signature(grid) == pin["sha256"], "flow grid content")
    return grid


def run(cache, bars, dest):
    verify("ORIGIN", "INPUT", "FLOW")
    dest.mkdir()
    frame = assemble(cache, bars)
    np.save(dest/"grid.npy", frame[ORDER].to_numpy(dtype="<i8"), allow_pickle=False)
    write_json(dest/"grid.json", dict(sha256=signature(frame), fields=ORDER, rows=len(frame), gap=GAP,
                                      origin=START, step_ms=5*M, end_exclusive=END))
    d = START+(frame.h+1)*M
    part = np.select([d < PRIMARY, d < RECENT], ["past", "primary"], default="recent")
    month = pd.to_datetime(d, utc=True, unit="ms").dt.strftime("%Y-%m")
    summary = pd.DataFrame(dict(window=part, month=month, rows=1, missing_um=(frame.u == GAP)*1,
        missing_cm=(frame.c == GAP)*1, missing_p=(frame.p == GAP)*1,
        bar_issue=1-frame.bar, wide=1-frame.quiet, eligible=frame.ok,
        agreement=((frame.ok > 0) & (frame.q != 0))*1))
    stats = summary.groupby(["window", "month"], sort=False).sum().reset_index()
    save(stats, dest/"availability.csv")
    print(stats.drop(columns="month").groupby("window").sum().to_string())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
